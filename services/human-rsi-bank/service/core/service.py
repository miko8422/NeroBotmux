"""Core business service for the local human-RSI knowledge bank."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from service.db import Database
from service.policies import LEVELS, level_rank, validate_transition
from service.retrieval import ContextRetriever


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def row_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class KnowledgeBankService:
    def __init__(self, db: Database):
        self.db = db
        self.connection = db.connection
        self.retriever = ContextRetriever(self.connection)

    def _require_user(self, user_id: str) -> None:
        row = self.connection.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown user: {user_id}")

    def create_user(self, display_name: str, user_id: str | None = None, settings: dict[str, Any] | None = None) -> dict[str, Any]:
        if not display_name.strip():
            raise ValueError("display_name is required")
        user_id = user_id or new_id("usr")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO users(id, display_name, settings_json) VALUES (?, ?, ?)",
                (user_id, display_name.strip(), json.dumps(settings or {}, sort_keys=True)),
            )
        return self.get_user(user_id)  # type: ignore[return-value]

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        return row_dict(self.connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone())

    def upsert_concept(
        self,
        concept_id: str,
        canonical_term: str,
        domain: str,
        scope_statement: str | None = None,
        reference_uri: str | None = None,
        aliases: Iterable[str] = (),
        ontology_version: str = "1",
    ) -> dict[str, Any]:
        if not concept_id.strip() or not canonical_term.strip() or not domain.strip():
            raise ValueError("concept_id, canonical_term, and domain are required")
        with self.db.transaction() as conn:
            existing = conn.execute("SELECT id FROM concepts WHERE concept_id=?", (concept_id,)).fetchone()
            if existing:
                conn.execute(
                    """UPDATE concepts SET canonical_term=?, domain=?, scope_statement=?, reference_uri=?, ontology_version=?, status='active', updated_at=CURRENT_TIMESTAMP WHERE concept_id=?""",
                    (canonical_term.strip(), domain.strip(), scope_statement, reference_uri, ontology_version, concept_id),
                )
            else:
                conn.execute(
                    """INSERT INTO concepts(concept_id, canonical_term, domain, scope_statement, reference_uri, ontology_version) VALUES (?,?,?,?,?,?)""",
                    (concept_id, canonical_term.strip(), domain.strip(), scope_statement, reference_uri, ontology_version),
                )
            for alias in aliases:
                if alias and alias.strip():
                    conn.execute("INSERT OR IGNORE INTO concept_aliases(concept_id, alias) VALUES (?,?)", (concept_id, alias.strip()))
            self._refresh_fts(conn, concept_id)
        return row_dict(self.connection.execute("SELECT * FROM concepts WHERE concept_id=?", (concept_id,)).fetchone())  # type: ignore[return-value]

    def add_alias(self, concept_id: str, alias: str, alias_type: str = "alternate") -> None:
        self._require_concept(concept_id)
        with self.db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO concept_aliases(concept_id, alias, alias_type) VALUES (?,?,?)", (concept_id, alias, alias_type))
            self._refresh_fts(conn, concept_id)

    def add_edge(self, from_concept_id: str, to_concept_id: str, edge_type: str, weight: float = 1.0, source: str | None = None) -> dict[str, Any]:
        self._require_concept(from_concept_id)
        self._require_concept(to_concept_id)
        if from_concept_id == to_concept_id:
            raise ValueError("Concept self-edges are not allowed")
        if edge_type not in {"prerequisite", "part_of", "related", "contrast", "supersedes"}:
            raise ValueError(f"Unknown edge type: {edge_type}")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO concept_edges(from_concept_id,to_concept_id,edge_type,weight,source) VALUES (?,?,?,?,?)",
                (from_concept_id, to_concept_id, edge_type, weight, source),
            )
        return row_dict(self.connection.execute("SELECT * FROM concept_edges WHERE from_concept_id=? AND to_concept_id=? AND edge_type=?", (from_concept_id, to_concept_id, edge_type)).fetchone())  # type: ignore[return-value]

    def add_skill(self, concept_id: str, skill_type: str, rubric: str, reference_uri: str | None = None, version: str = "1") -> dict[str, Any]:
        self._require_concept(concept_id)
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO atomic_skills(concept_id,skill_type,rubric,reference_uri,version) VALUES (?,?,?,?,?)",
                (concept_id, skill_type, rubric, reference_uri, version),
            )
        return row_dict(self.connection.execute("SELECT * FROM atomic_skills WHERE concept_id=? AND skill_type=? AND version=?", (concept_id, skill_type, version)).fetchone())  # type: ignore[return-value]

    def _require_concept(self, concept_id: str) -> None:
        if self.connection.execute("SELECT 1 FROM concepts WHERE concept_id=?", (concept_id,)).fetchone() is None:
            raise ValueError(f"Unknown concept: {concept_id}")

    def _refresh_fts(self, conn: Any, concept_id: str) -> None:
        row = conn.execute("SELECT canonical_term, scope_statement FROM concepts WHERE concept_id=?", (concept_id,)).fetchone()
        if not row:
            return
        aliases = " ".join(r[0] for r in conn.execute("SELECT alias FROM concept_aliases WHERE concept_id=?", (concept_id,)).fetchall())
        conn.execute("DELETE FROM concept_fts WHERE concept_id=?", (concept_id,))
        conn.execute("INSERT INTO concept_fts(concept_id,canonical_term,scope_statement,aliases) VALUES (?,?,?,?)", (concept_id, row[0], row[1] or "", aliases))

    def start_session(self, user_id: str, harness: str, provider: str | None = None, model: str | None = None, external_session_id: str | None = None, project_scope: str | None = None, capture_mode: str = "evidence_only") -> dict[str, Any]:
        self._require_user(user_id)
        session_id = new_id("sess")
        with self.db.transaction() as conn:
            if external_session_id:
                existing = conn.execute("SELECT * FROM sessions WHERE harness=? AND external_session_id=?", (harness, external_session_id)).fetchone()
                if existing:
                    return row_dict(existing)  # type: ignore[return-value]
            conn.execute(
                """INSERT INTO sessions(id,user_id,harness,provider,model,external_session_id,project_scope,capture_mode) VALUES (?,?,?,?,?,?,?,?)""",
                (session_id, user_id, harness, provider, model, external_session_id, project_scope, capture_mode),
            )
        return row_dict(self.connection.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())  # type: ignore[return-value]

    def end_session(self, session_id: str) -> dict[str, Any]:
        with self.db.transaction() as conn:
            conn.execute("UPDATE sessions SET ended_at=CURRENT_TIMESTAMP WHERE id=?", (session_id,))
        row = self.connection.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown session: {session_id}")
        return dict(row)

    def record_event(self, user_id: str, event: dict[str, Any]) -> dict[str, Any]:
        self._require_user(user_id)
        event_id = event.get("event_id") or new_id("evt")
        source_hash = event.get("source_hash")
        if source_hash is None:
            canonical = json.dumps(event, sort_keys=True, separators=(",", ":"))
            source_hash = hashlib.sha256(canonical.encode()).hexdigest()
        existing = self.connection.execute("SELECT * FROM evidence_events WHERE id=? OR (user_id=? AND source_hash=?)", (event_id, user_id, source_hash)).fetchone()
        if existing:
            return dict(existing)
        session_id = event.get("session_id")
        if session_id:
            s = self.connection.execute("SELECT user_id FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not s or s[0] != user_id:
                raise ValueError("session does not belong to user")
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO evidence_events(id,user_id,session_id,concept_id,source_type,event_type,evidence_type,excerpt,source_ref,source_hash,payload_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (event_id, user_id, session_id, event.get("concept_id"), event.get("source_type", "chat"), event.get("event_type", "event"), event.get("evidence_type"), event.get("excerpt"), event.get("source_ref"), source_hash, json.dumps(event.get("payload", {}), sort_keys=True), event.get("timestamp") or utc_now()),
            )
        return dict(self.connection.execute("SELECT * FROM evidence_events WHERE id=?", (event_id,)).fetchone())

    def record_evidence(self, user_id: str, concept_id: str, source_type: str, evidence_type: str, excerpt: str | None = None, session_id: str | None = None, source_ref: str | None = None, score: float | None = None, confidence: float | None = None, evaluator_model: str | None = None, evaluator_version: str | None = None, event_id: str | None = None, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        self._require_user(user_id)
        self._require_concept(concept_id)
        event = {
            "event_id": event_id or new_id("evt"), "session_id": session_id, "concept_id": concept_id,
            "source_type": source_type, "event_type": "evidence", "evidence_type": evidence_type,
            "excerpt": excerpt, "source_ref": source_ref, "score": score, "confidence": confidence,
            "evaluator_model": evaluator_model, "evaluator_version": evaluator_version, "payload": payload or {},
        }
        result = self.record_event(user_id, event)
        with self.db.transaction() as conn:
            conn.execute("UPDATE evidence_events SET score=?, confidence=?, evaluator_model=?, evaluator_version=? WHERE id=?", (score, confidence, evaluator_model, evaluator_version, result["id"]))
        return dict(self.connection.execute("SELECT * FROM evidence_events WHERE id=?", (result["id"],)).fetchone())

    def _current_state(self, user_id: str, concept_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT * FROM user_concept_state WHERE user_id=? AND concept_id=?", (user_id, concept_id)).fetchone()
        return dict(row) if row else {"user_id": user_id, "concept_id": concept_id, "level": "unseen", "confidence": 0.0, "desired_depth": None, "last_verified_at": None, "review_due_at": None, "user_override": 0, "current_misconception_count": 0, "state_version": 0}

    def get_state(self, user_id: str, concept_id: str) -> dict[str, Any]:
        self._require_user(user_id)
        self._require_concept(concept_id)
        return self._current_state(user_id, concept_id)

    def propose_update(self, user_id: str, concept_id: str, proposed_level: str, proposed_confidence: float, reason: str, evidence_ids: list[str] | None = None, evaluator_model: str | None = None, evaluator_version: str | None = None, requires_probe: bool = False, user_override: bool = False) -> dict[str, Any]:
        self._require_user(user_id)
        self._require_concept(concept_id)
        if proposed_level not in LEVELS or not 0 <= proposed_confidence <= 1:
            raise ValueError("invalid level or confidence")
        evidence_ids = evidence_ids or []
        evidence_types: list[str] = []
        for evidence_id in evidence_ids:
            row = self.connection.execute("SELECT evidence_type, user_id, concept_id FROM evidence_events WHERE id=?", (evidence_id,)).fetchone()
            if not row:
                raise ValueError(f"Unknown evidence: {evidence_id}")
            if row[1] != user_id or row[2] != concept_id:
                raise ValueError("evidence does not belong to user and concept")
            if row[0]:
                evidence_types.append(row[0])
        current = self._current_state(user_id, concept_id)
        validate_transition(current["level"], proposed_level, evidence_types, user_override=user_override)
        proposal_id = new_id("prop")
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO state_proposals(id,user_id,concept_id,old_level,proposed_level,old_confidence,proposed_confidence,reason,evidence_ids_json,evaluator_model,evaluator_version,requires_probe,user_override) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (proposal_id, user_id, concept_id, current["level"], proposed_level, current["confidence"], proposed_confidence, reason, json.dumps(evidence_ids), evaluator_model, evaluator_version, int(requires_probe), int(user_override)),
            )
        return dict(self.connection.execute("SELECT * FROM state_proposals WHERE id=?", (proposal_id,)).fetchone())

    def approve_update(self, proposal_id: str, note: str | None = None, actor_id: str = "local-user") -> dict[str, Any]:
        proposal = self.connection.execute("SELECT * FROM state_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not proposal:
            raise ValueError(f"Unknown proposal: {proposal_id}")
        if proposal["status"] != "pending":
            raise ValueError("proposal has already been reviewed")
        before = self._current_state(proposal["user_id"], proposal["concept_id"])
        evidence_ids = json.loads(proposal["evidence_ids_json"])
        user_override = bool(proposal["user_override"]) or (any(self.connection.execute("SELECT evidence_type FROM evidence_events WHERE id=?", (eid,)).fetchone()[0] == "explicit_user_override" for eid in evidence_ids) if evidence_ids else False)
        validate_transition(before["level"], proposal["proposed_level"], [self.connection.execute("SELECT evidence_type FROM evidence_events WHERE id=?", (eid,)).fetchone()[0] for eid in evidence_ids], user_override=user_override)
        with self.db.transaction() as conn:
            conn.execute(
                """INSERT INTO user_concept_state(user_id,concept_id,level,confidence,last_verified_at,user_override,state_version) VALUES (?,?,?,?,CURRENT_TIMESTAMP,?,1) ON CONFLICT(user_id,concept_id) DO UPDATE SET level=excluded.level,confidence=excluded.confidence,last_verified_at=CURRENT_TIMESTAMP,user_override=excluded.user_override,state_version=user_concept_state.state_version+1,updated_at=CURRENT_TIMESTAMP""",
                (proposal["user_id"], proposal["concept_id"], proposal["proposed_level"], proposal["proposed_confidence"], int(user_override),),
            )
            conn.execute("UPDATE state_proposals SET status='approved', reviewed_at=CURRENT_TIMESTAMP, review_note=? WHERE id=?", (note, proposal_id))
            conn.execute("INSERT INTO audit_log(id,user_id,actor_type,actor_id,action,target_type,target_id,before_json,after_json,reason) VALUES (?,?,?,?,?,?,?,?,?,?)", (new_id("aud"), proposal["user_id"], "user", actor_id, "approve_update", "state_proposal", proposal_id, json.dumps(before, sort_keys=True), json.dumps({"level": proposal["proposed_level"], "confidence": proposal["proposed_confidence"]}, sort_keys=True), note or proposal["reason"]))
        return self.get_state(proposal["user_id"], proposal["concept_id"])

    def reject_update(self, proposal_id: str, note: str | None = None, actor_id: str = "local-user") -> dict[str, Any]:
        row = self.connection.execute("SELECT * FROM state_proposals WHERE id=?", (proposal_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown proposal: {proposal_id}")
        if row["status"] != "pending":
            raise ValueError("proposal has already been reviewed")
        with self.db.transaction() as conn:
            conn.execute("UPDATE state_proposals SET status='rejected', reviewed_at=CURRENT_TIMESTAMP, review_note=? WHERE id=?", (note, proposal_id))
            conn.execute("INSERT INTO audit_log(id,user_id,actor_type,actor_id,action,target_type,target_id,reason) VALUES (?,?,?,?,?,?,?,?)", (new_id("aud"), row["user_id"], "user", actor_id, "reject_update", "state_proposal", proposal_id, note or row["reason"]))
        return dict(self.connection.execute("SELECT * FROM state_proposals WHERE id=?", (proposal_id,)).fetchone())

    def run_probe(self, user_id: str, concept_id: str) -> dict[str, Any]:
        """Return a short user-facing verification probe without changing state."""
        state = self.get_state(user_id, concept_id)
        queued = self.connection.execute(
            "SELECT question FROM review_queue WHERE user_id=? AND concept_id=? AND status IN ('pending','open') ORDER BY priority DESC, due_at ASC LIMIT 1",
            (user_id, concept_id),
        ).fetchone()
        question = queued[0] if queued and queued[0] else self.default_probe(concept_id, state["level"])
        return {
            "user_id": user_id,
            "concept_id": concept_id,
            "level": state["level"],
            "confidence": state["confidence"],
            "question": question,
            "requires_user_response": True,
        }

    def default_probe(self, concept_id: str, level: str = "recognized") -> str:
        row = self.connection.execute("SELECT canonical_term FROM concepts WHERE concept_id=?", (concept_id,)).fetchone()
        term = row[0] if row else concept_id
        return {
            "unseen": f"What do you already know about {term}?",
            "encountered": f"Explain {term} in your own words.",
            "recognized": f"Explain the core mechanism and one limitation of {term}.",
            "can_explain": f"Apply {term} to a new example.",
            "can_apply": f"Compare {term} with a closely related alternative.",
            "can_transfer": f"Teach {term} using a new architecture or use case.",
            "mastered": f"Identify a recent change or edge case involving {term}.",
        }.get(level, f"What do you already know about {term}?")

    @staticmethod
    def _refresh_misconception_count(conn: Any, user_id: str, concept_id: str) -> int:
        """Synchronize the materialized open-misconception count on user state."""
        count = conn.execute(
            "SELECT COUNT(*) FROM misconceptions WHERE user_id=? AND concept_id=? AND status IN ('open','active')",
            (user_id, concept_id),
        ).fetchone()[0]
        # A misconception is itself evidence that the concept has been seen. Keep
        # an unseen level when no approved state exists, while preserving all
        # existing level/confidence and override fields on conflict.
        conn.execute(
            """INSERT INTO user_concept_state(user_id,concept_id,level,confidence,current_misconception_count)
               VALUES (?,?, 'unseen', 0.0, ?)
               ON CONFLICT(user_id,concept_id) DO UPDATE SET
                 current_misconception_count=excluded.current_misconception_count,
                 updated_at=CURRENT_TIMESTAMP""",
            (user_id, concept_id, count),
        )
        return count

    def record_misconception(self, user_id: str, concept_id: str, statement: str, evidence_ids: list[str] | None = None) -> dict[str, Any]:
        self._require_user(user_id)
        self._require_concept(concept_id)
        evidence_ids = evidence_ids or []
        existing = self.connection.execute(
            "SELECT * FROM misconceptions WHERE user_id=? AND concept_id=? AND statement=? AND status IN ('open','active')",
            (user_id, concept_id, statement),
        ).fetchone()
        if existing:
            merged = list(dict.fromkeys(json.loads(existing["evidence_ids_json"]) + evidence_ids))
            with self.db.transaction() as conn:
                conn.execute("UPDATE misconceptions SET last_observed_at=CURRENT_TIMESTAMP, evidence_ids_json=? WHERE id=?", (json.dumps(merged), existing["id"]))
                self._refresh_misconception_count(conn, user_id, concept_id)
            return dict(self.connection.execute("SELECT * FROM misconceptions WHERE id=?", (existing["id"],)).fetchone())
        misconception_id = new_id("mis")
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO misconceptions(id,user_id,concept_id,statement,evidence_ids_json) VALUES (?,?,?,?,?)",
                (misconception_id, user_id, concept_id, statement, json.dumps(evidence_ids)),
            )
            self._refresh_misconception_count(conn, user_id, concept_id)
        return dict(self.connection.execute("SELECT * FROM misconceptions WHERE id=?", (misconception_id,)).fetchone())

    def resolve_misconceptions(self, user_id: str, concept_id: str, evidence_ids: list[str] | None = None) -> int:
        self._require_user(user_id)
        self._require_concept(concept_id)
        with self.db.transaction() as conn:
            cursor = conn.execute(
                "UPDATE misconceptions SET status='resolved', resolved_at=CURRENT_TIMESTAMP, last_observed_at=CURRENT_TIMESTAMP WHERE user_id=? AND concept_id=? AND status IN ('open','active')",
                (user_id, concept_id),
            )
            self._refresh_misconception_count(conn, user_id, concept_id)
        return cursor.rowcount

    def get_context(self, user_id: str, topic: str, budget: int = 8) -> dict[str, Any]:
        self._require_user(user_id)
        return self.retriever.get_context(user_id, topic, budget)

    def search_concepts(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        return self.retriever.search_concepts(query, limit)

    def proposals_for_evidence(self, user_id: str, evidence_id: str) -> list[dict[str, Any]]:
        self._require_user(user_id)
        pattern = f"%\"{evidence_id}\"%"
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM state_proposals WHERE user_id=? AND evidence_ids_json LIKE ? ORDER BY created_at",
            (user_id, pattern),
        ).fetchall()]

    def misconceptions_for_evidence(self, user_id: str, evidence_id: str) -> list[dict[str, Any]]:
        self._require_user(user_id)
        pattern = f"%\"{evidence_id}\"%"
        return [dict(row) for row in self.connection.execute(
            "SELECT * FROM misconceptions WHERE user_id=? AND evidence_ids_json LIKE ? ORDER BY first_observed_at",
            (user_id, pattern),
        ).fetchall()]

    def list_proposals(self, user_id: str, status: str = "pending") -> list[dict[str, Any]]:
        self._require_user(user_id)
        return [dict(r) for r in self.connection.execute("SELECT * FROM state_proposals WHERE user_id=? AND status=? ORDER BY created_at", (user_id, status)).fetchall()]

    def list_review_queue(self, user_id: str, status: str = "pending") -> list[dict[str, Any]]:
        self._require_user(user_id)
        return [dict(r) for r in self.connection.execute("SELECT * FROM review_queue WHERE user_id=? AND status=? ORDER BY priority DESC, due_at", (user_id, status)).fetchall()]

    def complete_review(self, review_id: str) -> dict[str, Any]:
        row = self.connection.execute("SELECT * FROM review_queue WHERE id=?", (review_id,)).fetchone()
        if not row:
            raise ValueError(f"Unknown review item: {review_id}")
        with self.db.transaction() as conn:
            conn.execute("UPDATE review_queue SET status='completed', completed_at=CURRENT_TIMESTAMP WHERE id=?", (review_id,))
        return dict(self.connection.execute("SELECT * FROM review_queue WHERE id=?", (review_id,)).fetchone())

    def get_state_history(self, user_id: str, concept_id: str | None = None) -> list[dict[str, Any]]:
        self._require_user(user_id)
        if concept_id:
            self._require_concept(concept_id)
            rows = self.connection.execute(
                """SELECT a.* FROM audit_log a
                   WHERE a.user_id=? AND (
                     a.target_id IN (SELECT id FROM state_proposals WHERE user_id=? AND concept_id=?)
                     OR (a.target_type='user_data' AND a.target_id=?)
                   ) ORDER BY a.created_at""",
                (user_id, user_id, concept_id, user_id),
            ).fetchall()
        else:
            rows = self.connection.execute("SELECT * FROM audit_log WHERE user_id=? ORDER BY created_at", (user_id,)).fetchall()
        return [dict(row) for row in rows]

    def dashboard_summary(self, user_id: str) -> dict[str, Any]:
        self._require_user(user_id)
        counts = {level: self.connection.execute("SELECT COUNT(*) FROM user_concept_state WHERE user_id=? AND level=?", (user_id, level)).fetchone()[0] for level in LEVELS}
        return {
            "user_id": user_id,
            "levels": counts,
            "pending_proposals": self.connection.execute("SELECT COUNT(*) FROM state_proposals WHERE user_id=? AND status='pending'", (user_id,)).fetchone()[0],
            "open_reviews": self.connection.execute("SELECT COUNT(*) FROM review_queue WHERE user_id=? AND status IN ('pending','open')", (user_id,)).fetchone()[0],
            "evidence_events": self.connection.execute("SELECT COUNT(*) FROM evidence_events WHERE user_id=?", (user_id,)).fetchone()[0],
            "concepts_with_state": self.connection.execute("SELECT COUNT(*) FROM user_concept_state WHERE user_id=?", (user_id,)).fetchone()[0],
        }

    def create_review_item(self, user_id: str, concept_id: str, reason: str, question: str | None = None, priority: int = 0, due_at: str | None = None) -> dict[str, Any]:
        self._require_user(user_id)
        self._require_concept(concept_id)
        item_id = new_id("rev")
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO review_queue(id,user_id,concept_id,reason,question,priority,due_at) VALUES (?,?,?,?,?,?,?)", (item_id, user_id, concept_id, reason, question, priority, due_at))
        return dict(self.connection.execute("SELECT * FROM review_queue WHERE id=?", (item_id,)).fetchone())

    def export_bank(self, user_id: str) -> dict[str, Any]:
        self._require_user(user_id)
        tables = ["users", "sessions", "concepts", "concept_aliases", "concept_edges", "atomic_skills", "user_concept_state", "evidence_events", "state_proposals", "misconceptions", "review_queue", "audit_log"]
        result: dict[str, Any] = {"schema_version": 1, "exported_at": utc_now()}
        for table in tables:
            if table == "users":
                rows = self.connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchall()
            elif table in {"sessions", "user_concept_state", "evidence_events", "state_proposals", "misconceptions", "review_queue", "audit_log"}:
                rows = self.connection.execute(f"SELECT * FROM {table} WHERE user_id=?", (user_id,)).fetchall()
            elif table in {"concepts", "concept_aliases", "concept_edges", "atomic_skills"}:
                rows = self.connection.execute(f"SELECT * FROM {table}").fetchall()
            result[table] = [dict(r) for r in rows]
        return result

    def export_to_file(self, user_id: str, path: str | Path) -> Path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(self.export_bank(user_id), indent=2, sort_keys=True), encoding="utf-8")
        return destination

    def delete_user_data(self, user_id: str) -> None:
        self._require_user(user_id)
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO audit_log(id,user_id,actor_type,actor_id,action,target_type,target_id,reason) VALUES (?,?,?,?,?,?,?,?)", (new_id("aud"), user_id, "user", user_id, "delete_user_data", "user_data", user_id, "User-requested deletion"))
            for table in ("review_queue", "misconceptions", "state_proposals", "evidence_events", "user_concept_state", "sessions"):
                conn.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))

    def import_bank(self, payload: dict[str, Any], user_id: str | None = None) -> dict[str, int]:
        """Import an exported bank without overwriting existing rows."""
        tables = [
            "users", "concepts", "concept_aliases", "concept_edges", "atomic_skills",
            "sessions", "user_concept_state", "evidence_events", "state_proposals",
            "misconceptions", "review_queue", "audit_log",
        ]
        user_scoped = {"sessions", "user_concept_state", "evidence_events", "state_proposals", "misconceptions", "review_queue", "audit_log"}
        counts: dict[str, int] = {}
        with self.db.transaction() as conn:
            for table in tables:
                rows = payload.get(table, [])
                inserted = 0
                columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
                for row in rows:
                    if user_id and table == "users" and row.get("id") != user_id:
                        continue
                    if user_id and table in user_scoped and row.get("user_id") != user_id:
                        continue
                    values = [(row.get(column)) for column in columns if column in row]
                    names = [column for column in columns if column in row]
                    if not names:
                        continue
                    placeholders = ",".join("?" for _ in names)
                    cursor = conn.execute(
                        f"INSERT OR IGNORE INTO {table}({','.join(names)}) VALUES ({placeholders})",
                        values,
                    )
                    inserted += cursor.rowcount if cursor.rowcount > 0 else 0
                counts[table] = inserted
        return counts
