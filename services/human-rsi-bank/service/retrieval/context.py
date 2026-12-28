"""Topic-aware context retrieval for provider-neutral harness adapters."""
from __future__ import annotations
import sqlite3
from typing import Any

class ContextRetriever:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    def _search_concepts(self, topic: str, limit: int):
        pattern = f"%{topic.strip()}%"
        try:
            return list(self.connection.execute(
                """SELECT c.* FROM concepts c
                   LEFT JOIN concept_aliases a ON a.concept_id = c.concept_id
                   WHERE c.status = 'active'
                     AND (lower(c.canonical_term) LIKE lower(?)
                      OR lower(c.concept_id) LIKE lower(?)
                      OR lower(COALESCE(c.scope_statement, '')) LIKE lower(?)
                      OR lower(COALESCE(a.alias, '')) LIKE lower(?))
                   GROUP BY c.id
                   ORDER BY CASE WHEN lower(c.canonical_term)=lower(?) THEN 0 ELSE 1 END,
                            c.canonical_term LIMIT ?""",
                (pattern, pattern, pattern, pattern, topic.strip(), limit),
            ).fetchall())
        except sqlite3.OperationalError:
            return []

    def _prerequisites(self, concept_id: str) -> list[str]:
        try:
            rows = self.connection.execute(
                "SELECT from_concept_id FROM concept_edges WHERE to_concept_id=? AND edge_type='prerequisite' ORDER BY from_concept_id",
                (concept_id,),
            ).fetchall()
            return [row[0] for row in rows]
        except sqlite3.OperationalError:
            return []

    def _misconceptions(self, user_id: str, concept_id: str) -> list[str]:
        try:
            rows = self.connection.execute(
                "SELECT statement FROM misconceptions WHERE user_id=? AND concept_id=? AND status IN ('open','active') ORDER BY last_observed_at DESC LIMIT 5",
                (user_id, concept_id),
            ).fetchall()
            return [row[0] for row in rows]
        except sqlite3.OperationalError:
            return []

    def _next_probe(self, user_id: str, concept_id: str, level: str) -> str:
        try:
            row = self.connection.execute(
                "SELECT question FROM review_queue WHERE user_id=? AND concept_id=? AND status IN ('pending','open') ORDER BY priority DESC, due_at ASC LIMIT 1",
                (user_id, concept_id),
            ).fetchone()
            if row and row[0]:
                return row[0]
        except sqlite3.OperationalError:
            pass
        return {
            "unseen": "What do you already know about this term?",
            "encountered": "Explain the term in your own words.",
            "recognized": "Explain the core mechanism and one limitation.",
            "can_explain": "Apply the concept to a new example.",
            "can_apply": "Compare this concept with a closely related alternative.",
            "can_transfer": "Teach the concept using a new architecture or use case.",
            "mastered": "Identify a recent change or edge case involving this concept.",
        }.get(level, "What do you already know about this term?")

    def get_context(self, user_id: str, topic: str, budget: int = 8) -> dict[str, Any]:
        if not topic or not topic.strip():
            raise ValueError("topic is required")
        if budget < 1:
            raise ValueError("budget must be at least 1")
        nodes = []
        for row in self._search_concepts(topic, min(budget, 50))[:budget]:
            state = self.connection.execute(
                "SELECT level, confidence, desired_depth, last_verified_at, review_due_at FROM user_concept_state WHERE user_id=? AND concept_id=?",
                (user_id, row["concept_id"]),
            ).fetchone()
            level = state["level"] if state else "unseen"
            node = {
                "concept_id": row["concept_id"],
                "term": row["canonical_term"],
                "domain": row["domain"],
                "level": level,
                "confidence": float(state["confidence"]) if state else 0.0,
                "desired_depth": state["desired_depth"] if state else None,
                "prerequisites": self._prerequisites(row["concept_id"]),
                "misconceptions": self._misconceptions(user_id, row["concept_id"]),
                "next_probe": self._next_probe(user_id, row["concept_id"], level),
                "last_verified_at": state["last_verified_at"] if state else None,
                "review_due_at": state["review_due_at"] if state else None,
            }
            nodes.append(node)
        advanced = {"can_apply", "can_transfer", "mastered"}
        policy = {
            "skip_levels": ["unseen", "encountered", "recognized"] if nodes and all(n["level"] in advanced for n in nodes) else [],
            "probe_if_uncertain": True,
            "prefer_transfer_examples": bool(nodes and all(n["level"] in advanced for n in nodes)),
            "prefer_prerequisites": not bool(nodes and all(n["level"] in advanced for n in nodes)),
        }
        return {"schema_version": 1, "topic": topic.strip(), "nodes": nodes, "response_policy": policy}

    def search_concepts(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        return [dict(row) for row in self._search_concepts(query, limit)]
