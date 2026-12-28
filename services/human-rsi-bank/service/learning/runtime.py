"""Adaptive learning runtime built on the approved competency state."""
from __future__ import annotations

from typing import Any

from service.core import KnowledgeBankService
from service.policies import LEVELS, level_rank


class LearningRuntime:
    def __init__(self, service: KnowledgeBankService):
        self.service = service

    def context(self, user_id: str, topic: str, budget: int = 8) -> dict[str, Any]:
        context = self.service.get_context(user_id, topic, budget)
        nodes = context["nodes"]
        if not nodes:
            context["learning_action"] = "introduce_topic"
        elif all(node["level"] == "mastered" for node in nodes):
            context["learning_action"] = "challenge_with_transfer"
        elif any(node["level"] in {"unseen", "encountered"} for node in nodes):
            context["learning_action"] = "build_foundation"
        elif any(node["confidence"] < 0.65 for node in nodes):
            context["learning_action"] = "verify_uncertain_subskills"
        else:
            context["learning_action"] = "explain_and_apply"
        return context

    def learning_plan(self, user_id: str, topic: str, limit: int = 5) -> dict[str, Any]:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        candidates = self.service.search_concepts(topic, max(limit * 3, limit))
        steps: list[dict[str, Any]] = []
        seen: set[str] = set()
        for concept in candidates:
            concept_id = concept["concept_id"]
            if concept_id in seen:
                continue
            seen.add(concept_id)
            state = self.service.get_state(user_id, concept_id)
            if state["level"] == "mastered" and state["confidence"] >= 0.8:
                continue
            context = self.service.get_context(user_id, concept["canonical_term"], 1)
            node = context["nodes"][0] if context["nodes"] else {}
            steps.append({
                "order": len(steps) + 1,
                "concept_id": concept_id,
                "term": concept["canonical_term"],
                "current_level": state["level"],
                "confidence": state["confidence"],
                "prerequisites": node.get("prerequisites", []),
                "next_probe": node.get("next_probe"),
                "recommended_action": self._action_for(state["level"], state["confidence"]),
            })
            if len(steps) >= limit:
                break
        return {"user_id": user_id, "topic": topic, "steps": steps}

    @staticmethod
    def _action_for(level: str, confidence: float) -> str:
        if level in {"unseen", "encountered"}:
            return "explain_core_concept"
        if level == "recognized":
            return "ask_for_user_explanation"
        if level == "can_explain" or confidence < 0.65:
            return "apply_to_new_example"
        if level == "can_apply":
            return "compare_or_diagnose"
        return "transfer_or_teach"

    def review_next(self, user_id: str) -> dict[str, Any] | None:
        queue = self.service.list_review_queue(user_id)
        return queue[0] if queue else None

    def complete_review(self, review_id: str) -> dict[str, Any]:
        return self.service.complete_review(review_id)
