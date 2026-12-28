from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from service.api.app import create_app
from service.core import KnowledgeBankService
from service.db import Database


class KnowledgeBankContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.service = KnowledgeBankService(self.db)
        self.service.create_user("Test User", "u1")
        self.service.create_user("Other User", "u2")
        self.service.upsert_concept("llm.attention.kv_cache", "KV cache", "llm", "Reuse key/value tensors during decoding", aliases=["kv cache", "KV-cache"])
        self.service.upsert_concept("llm.transformer.decode", "Transformer decoding", "llm")
        self.service.add_edge("llm.transformer.decode", "llm.attention.kv_cache", "prerequisite")

    def tearDown(self) -> None:
        self.db.close()

    def test_schema_and_seed_records(self) -> None:
        tables = {row[0] for row in self.db.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in {"users", "sessions", "concepts", "concept_edges", "user_concept_state", "evidence_events", "state_proposals", "audit_log"}:
            self.assertIn(table, tables)
        self.assertEqual(self.service.search_concepts("KV")[0]["concept_id"], "llm.attention.kv_cache")

    def test_news_exposure_only_advances_to_encountered(self) -> None:
        evidence = self.service.record_evidence("u1", "llm.attention.kv_cache", "news", "mention", "Read about KV cache")
        proposal = self.service.propose_update("u1", "llm.attention.kv_cache", "encountered", 0.7, "News exposure", [evidence["id"]])
        state = self.service.approve_update(proposal["id"])
        self.assertEqual(state["level"], "encountered")
        with self.assertRaises(ValueError):
            self.service.propose_update("u1", "llm.attention.kv_cache", "mastered", 0.9, "Exposure only", [evidence["id"]])

    def test_correct_explanation_requires_evidence_and_is_approvable(self) -> None:
        evidence = self.service.record_evidence("u1", "llm.attention.kv_cache", "chat", "correct_explanation", "It reuses keys and values across decode steps", confidence=0.8)
        proposal = self.service.propose_update("u1", "llm.attention.kv_cache", "can_explain", 0.8, "Accurate explanation", [evidence["id"]])
        self.assertEqual(proposal["status"], "pending")
        state = self.service.approve_update(proposal["id"], "Reviewed")
        self.assertEqual(state["level"], "can_explain")
        self.assertGreaterEqual(state["state_version"], 1)
        audit = self.db.connection.execute("SELECT action FROM audit_log WHERE target_id=?", (proposal["id"],)).fetchone()
        self.assertEqual(audit[0], "approve_update")

    def test_event_idempotency(self) -> None:
        first = self.service.record_evidence("u1", "llm.attention.kv_cache", "chat", "question", "What is KV cache?", event_id="evt-fixed")
        second = self.service.record_evidence("u1", "llm.attention.kv_cache", "chat", "question", "What is KV cache?", event_id="evt-fixed")
        self.assertEqual(first["id"], second["id"])
        count = self.db.connection.execute("SELECT COUNT(*) FROM evidence_events WHERE id=?", (first["id"],)).fetchone()[0]
        self.assertEqual(count, 1)

    def test_session_project_scope_is_enforced(self) -> None:
        session = self.service.start_session("u1", "codex", "openai", "codex", project_scope="project-a")
        with self.assertRaises(ValueError):
            self.service.record_evidence("u2", "llm.attention.kv_cache", "chat", "mention", session_id=session["id"])

    def test_context_includes_state_and_prerequisite(self) -> None:
        context = self.service.get_context("u1", "KV cache", budget=2)
        self.assertEqual(context["topic"], "KV cache")
        self.assertEqual(context["nodes"][0]["concept_id"], "llm.attention.kv_cache")
        self.assertIn("llm.transformer.decode", context["nodes"][0]["prerequisites"])

    def test_user_override_can_promote_without_evidence(self) -> None:
        proposal = self.service.propose_update("u1", "llm.attention.kv_cache", "mastered", 1.0, "Explicit user correction", user_override=True)
        state = self.service.approve_update(proposal["id"])
        self.assertEqual(state["level"], "mastered")
        self.assertEqual(state["user_override"], 1)

    def test_export_import_preserves_state_history(self) -> None:
        evidence = self.service.record_evidence("u1", "llm.attention.kv_cache", "chat", "correct_explanation", "Explanation", event_id="export-event")
        proposal = self.service.propose_update("u1", "llm.attention.kv_cache", "can_explain", 0.8, "Approved state", [evidence["id"]])
        self.service.approve_update(proposal["id"])
        payload = self.service.export_bank("u1")
        other_db = Database(":memory:")
        try:
            other = KnowledgeBankService(other_db)
            result = other.import_bank(payload, "u1")
            self.assertGreaterEqual(result["users"], 1)
            self.assertEqual(other.get_state("u1", "llm.attention.kv_cache")["level"], "can_explain")
            self.assertEqual(other.db.connection.execute("SELECT COUNT(*) FROM evidence_events WHERE id=?", (evidence["id"],)).fetchone()[0], 1)
        finally:
            other_db.close()

    def test_export_and_delete_user_data(self) -> None:
        self.service.record_evidence("u1", "llm.attention.kv_cache", "manual", "mention", "Export me")
        exported = self.service.export_bank("u1")
        self.assertEqual(exported["users"][0]["id"], "u1")
        self.assertTrue(exported["evidence_events"])
        self.service.delete_user_data("u1")
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM evidence_events WHERE user_id='u1'").fetchone()[0], 0)
        self.assertIsNotNone(self.service.get_user("u1"))

    def test_rejected_proposal_does_not_change_state(self) -> None:
        evidence = self.service.record_evidence("u1", "llm.attention.kv_cache", "chat", "correct_explanation", "Explanation")
        proposal = self.service.propose_update("u1", "llm.attention.kv_cache", "can_explain", 0.8, "Candidate", [evidence["id"]])
        self.service.reject_update(proposal["id"], "Needs a probe")
        self.assertEqual(self.service.get_state("u1", "llm.attention.kv_cache")["level"], "unseen")


class ApiContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app(":memory:"))

    def test_curator_event_and_transcript_endpoints(self) -> None:
        user = self.client.post("/users", json={"display_name": "Curated User", "user_id": "curated"})
        self.assertEqual(user.status_code, 200)
        concept = self.client.post("/concepts", json={"concept_id": "llm.attention.kv_cache", "canonical_term": "KV cache", "domain": "llm"})
        self.assertEqual(concept.status_code, 200)
        event = self.client.post("/curator/process-event", json={"user_id": "curated", "event": {"event_id": "api-e1", "event_type": "user_question", "text": "What is KV cache?"}})
        self.assertEqual(event.status_code, 200)
        self.assertEqual(len(event.json()["evidence"]), 1)
        transcript = self.client.post("/curator/process-transcript", json={"user_id": "curated", "dry_run": True, "transcript": {"messages": [{"id": "m1", "role": "user", "content": "Explain KV cache"}, {"id": "m2", "role": "assistant", "content": "It reuses keys and values"}]}})
        self.assertEqual(transcript.status_code, 200)
        self.assertEqual(transcript.json()["count"], 2)
        self.assertEqual(len(transcript.json()["events"][0]["candidates"]), 1)

    def test_health_user_concept_context(self) -> None:
        self.assertEqual(self.client.get("/health").status_code, 200)
        user = self.client.post("/users", json={"display_name": "API User", "user_id": "api-user"})
        self.assertEqual(user.status_code, 200)
        concept = self.client.post("/concepts", json={"concept_id": "agent.tool.mcp", "canonical_term": "MCP", "domain": "agent"})
        self.assertEqual(concept.status_code, 200)
        context = self.client.get("/context/api-user", params={"topic": "MCP"})
        self.assertEqual(context.status_code, 200)
        self.assertEqual(context.json()["nodes"][0]["concept_id"], "agent.tool.mcp")
        probe = self.client.get("/probe/api-user/agent.tool.mcp")
        self.assertEqual(probe.status_code, 200)
        self.assertTrue(probe.json()["requires_user_response"])
