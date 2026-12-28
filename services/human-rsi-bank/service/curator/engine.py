"""Phase 2 proposal engine built on the deterministic extractor."""
from __future__ import annotations

from typing import Any, Iterable

from service.core.service import KnowledgeBankService
from service.curator.extractor import ConceptEvidenceExtractor, EvidenceCandidate
from service.policies import LEVELS, level_rank

_ALLOWED_SOURCE_TYPES = {"chat", "news", "quiz", "manual", "import"}

_TARGET_LEVEL = {
    "mention": "encountered",
    "question": "recognized",
    "correct_explanation": "can_explain",
    "application": "can_apply",
    "comparison": "can_apply",
    "diagnosis": "can_apply",
    "transfer": "can_transfer",
    "teaching": "mastered",
}


class Curator:
    """Create evidence and reviewable proposals without mutating mastery."""

    def __init__(self, service: KnowledgeBankService, evaluator_model: str = "deterministic-curator", evaluator_version: str = "0.1"):
        self.service = service
        self.extractor = ConceptEvidenceExtractor(service.connection)
        self.evaluator_model = evaluator_model
        self.evaluator_version = evaluator_version

    def extract(self, event: dict[str, Any]) -> list[EvidenceCandidate]:
        return self.extractor.extract(event)

    def process_event(self, user_id: str, event: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
        if self.service.get_user(user_id) is None:
            raise ValueError(f"Unknown user: {user_id}")
        candidates = self.extract(event)
        result: dict[str, Any] = {"event_id": event.get("event_id"), "candidates": [c.to_dict() for c in candidates], "evidence": [], "proposals": [], "review_items": [], "errors": []}
        for candidate in candidates:
            try:
                if dry_run:
                    result["evidence"].append({"dry_run": True, **candidate.to_dict()})
                    continue
                # The ledger keeps a small, stable source-type vocabulary. Harness
                # names (for example ``codex``) remain available in payload while
                # being recorded as chat evidence.
                source_type = candidate.source_type if candidate.source_type in _ALLOWED_SOURCE_TYPES else "chat"
                evidence = self.service.record_evidence(
                    user_id=user_id,
                    concept_id=candidate.concept_id,
                    source_type=source_type,
                    evidence_type=candidate.evidence_type,
                    excerpt=candidate.excerpt,
                    session_id=event.get("session_id"),
                    source_ref=candidate.source_ref,
                    score=candidate.score,
                    confidence=candidate.confidence,
                    evaluator_model=self.evaluator_model,
                    evaluator_version=self.evaluator_version,
                    event_id=candidate.event_id,
                    payload={**candidate.payload, **({"adapter_source_type": candidate.source_type} if source_type != candidate.source_type else {})},
                )
                result["evidence"].append(evidence)
                prior_proposals = self.service.proposals_for_evidence(user_id, evidence["id"])
                if prior_proposals:
                    result["proposals"].extend(prior_proposals)
                    continue
                if candidate.evidence_type == "incorrect_explanation":
                    existing_misconceptions = self.service.misconceptions_for_evidence(user_id, evidence["id"])
                    if existing_misconceptions:
                        result.setdefault("misconceptions", []).extend(existing_misconceptions)
                        continue
                    misconception = self.service.record_misconception(user_id, candidate.concept_id, candidate.excerpt, [evidence["id"]])
                    result["review_items"].append(self.service.create_review_item(user_id, candidate.concept_id, "misconception requires verification", priority=10))
                    result.setdefault("misconceptions", []).append(misconception)
                    continue
                target = _TARGET_LEVEL.get(candidate.evidence_type)
                if target is None:
                    continue
                current = self.service.get_state(user_id, candidate.concept_id)
                if level_rank(target) <= level_rank(current["level"]):
                    continue
                proposal = self.service.propose_update(
                    user_id=user_id,
                    concept_id=candidate.concept_id,
                    proposed_level=target,
                    proposed_confidence=candidate.confidence,
                    reason=f"Curator observed {candidate.evidence_type} evidence",
                    evidence_ids=[evidence["id"]],
                    evaluator_model=self.evaluator_model,
                    evaluator_version=self.evaluator_version,
                    requires_probe=candidate.evidence_type in {"question", "correct_explanation"} and candidate.confidence < 0.75,
                )
                result["proposals"].append(proposal)
                if proposal["requires_probe"]:
                    result["review_items"].append(self.service.create_review_item(user_id, candidate.concept_id, "low-confidence evidence", question=self.service.default_probe(candidate.concept_id, target), priority=5))
            except Exception as exc:
                result["errors"].append({"concept_id": candidate.concept_id, "error": str(exc)})
        return result

    def process_events(self, user_id: str, events: Iterable[dict[str, Any]], dry_run: bool = False) -> list[dict[str, Any]]:
        return [self.process_event(user_id, event, dry_run=dry_run) for event in events]
