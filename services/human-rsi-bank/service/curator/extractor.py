"""Deterministic concept and evidence extraction for Phase 2.

The extractor is deliberately model-agnostic. A later model-backed extractor can
implement the same output shape and be evaluated against this deterministic
baseline.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
from typing import Any, Iterable


@dataclass(frozen=True)
class EvidenceCandidate:
    concept_id: str
    evidence_type: str
    excerpt: str
    confidence: float
    score: float | None
    source_type: str
    source_ref: str | None
    event_id: str
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConceptEvidenceExtractor:
    """Extract concept mentions from a structured conversation event."""

    def __init__(self, connection: Any):
        self.connection = connection

    def _concept_catalog(self) -> list[tuple[str, str, str, str]]:
        rows = self.connection.execute(
            """SELECT c.concept_id, c.canonical_term, COALESCE(c.scope_statement, ''),
                      COALESCE(group_concat(a.alias, char(31)), '')
               FROM concepts c LEFT JOIN concept_aliases a ON a.concept_id=c.concept_id
              WHERE c.status='active' GROUP BY c.concept_id ORDER BY length(c.canonical_term) DESC"""
        ).fetchall()
        return [(row[0], row[1], row[2], row[3]) for row in rows]

    @staticmethod
    def _event_text(event: dict[str, Any]) -> str:
        parts: list[str] = []
        event_type = str(event.get("event_type", "")).lower()
        # Assistant and tool output is context for evaluation, not evidence of
        # what the user knows unless the caller explicitly labels a user answer.
        if event_type in {"assistant_message", "assistant_response", "tool_result", "tool_output"} and not event.get("user_text") and not event.get("answer"):
            return ""
        keys = ("user_text", "text", "content", "question", "answer", "excerpt")
        for key in keys:
            value = event.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
        if isinstance(event.get("messages"), list):
            for message in event["messages"]:
                if isinstance(message, dict) and message.get("role") in {"user", "human"}:
                    content = message.get("content")
                    if isinstance(content, str):
                        parts.append(content.strip())
        return "\n".join(part for part in parts if part)

    @staticmethod
    def _classify(event: dict[str, Any], text: str) -> tuple[str, float, float | None]:
        explicit = event.get("evidence_type")
        score = event.get("score")
        confidence = event.get("confidence")
        if explicit:
            return str(explicit), float(confidence if confidence is not None else 0.7), score
        source_type = event.get("source_type", "chat")
        event_type = str(event.get("event_type", "user_message")).lower()
        if source_type == "news" or event_type in {"news", "news_item", "article"}:
            return "mention", float(confidence if confidence is not None else 0.25), score
        if event.get("correct") is True or event.get("is_correct") is True:
            return "correct_explanation", float(confidence if confidence is not None else 0.8), float(score if score is not None else 1.0)
        if event.get("correct") is False or event.get("is_correct") is False:
            return "incorrect_explanation", float(confidence if confidence is not None else 0.8), float(score if score is not None else 0.0)
        if event_type in {"user_correction", "correction"}:
            return "correction", float(confidence if confidence is not None else 0.8), score
        if event_type in {"application", "applied_example"}:
            return "application", float(confidence if confidence is not None else 0.75), score
        if event_type in {"comparison", "compare"}:
            return "comparison", float(confidence if confidence is not None else 0.75), score
        if event_type in {"transfer", "new_context"}:
            return "transfer", float(confidence if confidence is not None else 0.8), score
        if event_type in {"teaching", "teach_back"}:
            return "teaching", float(confidence if confidence is not None else 0.85), score
        if "?" in text or event_type in {"question", "user_question"}:
            return "question", float(confidence if confidence is not None else 0.4), score
        return "mention", float(confidence if confidence is not None else 0.3), score

    def extract(self, event: dict[str, Any]) -> list[EvidenceCandidate]:
        text = self._event_text(event)
        if not text:
            return []
        evidence_type, confidence, score = self._classify(event, text)
        source_type = str(event.get("source_type", "chat"))
        source_ref = event.get("source_ref")
        base_event_id = str(event.get("event_id") or event.get("id") or "event")
        lower_text = text.casefold()
        candidates: list[EvidenceCandidate] = []
        seen: set[str] = set()
        for concept_id, canonical, scope, aliases_blob in self._concept_catalog():
            terms = [canonical, concept_id, *[a for a in aliases_blob.split(chr(31)) if a]]
            matched = next((term for term in sorted(terms, key=len, reverse=True) if term.casefold() in lower_text), None)
            if matched is None or concept_id in seen:
                continue
            seen.add(concept_id)
            excerpt = text[:1200]
            candidates.append(EvidenceCandidate(
                concept_id=concept_id,
                evidence_type=evidence_type,
                excerpt=excerpt,
                confidence=max(0.0, min(1.0, confidence)),
                score=score,
                source_type=source_type,
                source_ref=source_ref,
                event_id=f"curator_{base_event_id}_{concept_id}",
                payload={"matched_term": matched, "scope_statement": scope, "event_type": event.get("event_type", "user_message")},
            ))
        return candidates
