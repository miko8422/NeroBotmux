from __future__ import annotations

import unittest

from service.core import KnowledgeBankService
from service.curator import ConceptEvidenceExtractor, Curator
from service.db import Database


class CuratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.service = KnowledgeBankService(self.db)
        self.service.create_user("Curator User", "u1")
        self.service.upsert_concept("llm.attention.kv_cache", "KV cache", "llm", aliases=["kv-cache"])
        self.service.upsert_concept("agent.tool.mcp", "MCP", "agent", aliases=["Model Context Protocol"])
        self.curator = Curator(self.service)

    def tearDown(self) -> None:
        self.db.close()

    def test_extractor_matches_canonical_terms_and_aliases(self) -> None:
        extractor = ConceptEvidenceExtractor(self.db.connection)
        candidates = extractor.extract({"event_id": "e1", "source_type": "news", "text": "MCP and KV-cache are relevant to modern agents."})
        self.assertEqual({c.concept_id for c in candidates}, {"llm.attention.kv_cache", "agent.tool.mcp"})
        self.assertTrue(all(c.evidence_type == "mention" for c in candidates))

    def test_assistant_output_is_not_user_evidence(self) -> None:
        extractor = ConceptEvidenceExtractor(self.db.connection)
        self.assertEqual(extractor.extract({"event_id": "assistant", "event_type": "assistant_message", "text": "KV cache reuses keys and values."}), [])

    def test_dry_run_does_not_write_evidence(self) -> None:
        result = self.curator.process_event("u1", {"event_id": "e2", "source_type": "chat", "text": "What is KV cache?"}, dry_run=True)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM evidence_events").fetchone()[0], 0)

    def test_question_creates_reviewable_recognition_proposal(self) -> None:
        result = self.curator.process_event("u1", {"event_id": "e3", "source_type": "chat", "event_type": "user_question", "text": "What is a KV cache?"})
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(len(result["proposals"]), 1)
        proposal = result["proposals"][0]
        self.assertEqual(proposal["proposed_level"], "recognized")
        self.assertEqual(proposal["status"], "pending")
        self.assertEqual(self.service.get_state("u1", "llm.attention.kv_cache")["level"], "unseen")

    def test_incorrect_explanation_creates_misconception_and_probe(self) -> None:
        result = self.curator.process_event("u1", {"event_id": "e4", "source_type": "quiz", "event_type": "quiz_answer", "correct": False, "text": "KV cache stores the entire model weights."})
        self.assertEqual(len(result["misconceptions"]), 1)
        self.assertEqual(len(result["review_items"]), 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM misconceptions WHERE status='open'").fetchone()[0], 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM review_queue WHERE status='pending'").fetchone()[0], 1)
        self.assertEqual(self.service.get_state("u1", "llm.attention.kv_cache")["current_misconception_count"], 1)
        self.service.resolve_misconceptions("u1", "llm.attention.kv_cache")
        self.assertEqual(self.service.get_state("u1", "llm.attention.kv_cache")["current_misconception_count"], 0)

    def test_correct_explanation_is_idempotent(self) -> None:
        event = {"event_id": "e5", "source_type": "chat", "event_type": "teach_back", "text": "KV cache reuses keys and values during decoding."}
        first = self.curator.process_event("u1", event)
        second = self.curator.process_event("u1", event)
        self.assertEqual(len(first["evidence"]), 1)
        self.assertEqual(len(second["evidence"]), 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM evidence_events").fetchone()[0], 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM state_proposals").fetchone()[0], 1)

    def test_incorrect_explanation_is_idempotent(self) -> None:
        event = {"event_id": "bad-e1", "source_type": "quiz", "event_type": "quiz_answer", "correct": False, "text": "KV cache stores the entire model weights."}
        first = self.curator.process_event("u1", event)
        second = self.curator.process_event("u1", event)
        self.assertEqual(len(first["misconceptions"]), 1)
        self.assertEqual(len(second["misconceptions"]), 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM misconceptions").fetchone()[0], 1)
        self.assertEqual(self.db.connection.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0], 1)

    def test_process_batch_returns_one_result_per_event(self) -> None:
        results = self.curator.process_events("u1", [
            {"event_id": "b1", "source_type": "news", "text": "MCP is a tool protocol."},
            {"event_id": "b2", "source_type": "chat", "text": "Explain KV cache?"},
        ])
        self.assertEqual(len(results), 2)
        self.assertTrue(all("candidates" in result for result in results))

    def test_transcript_ingestor_normalizes_roles_and_ingests(self) -> None:
        from service.curator import TranscriptIngestor

        ingestor = TranscriptIngestor(self.curator)
        transcript = {
            "messages": [
                {"id": "m-user", "role": "user", "content": "What is KV cache?"},
                {"id": "m-assistant", "role": "assistant", "content": "It stores attention keys and values."},
            ]
        }
        events = list(ingestor.normalize_many(transcript))
        self.assertEqual(events[0].user_text, "What is KV cache?")
        self.assertEqual(events[1].user_text, None)
        results = ingestor.ingest("u1", transcript)
        self.assertEqual(len(results), 2)
        self.assertEqual(len(results[0]["candidates"]), 1)
        self.assertEqual(results[1]["candidates"], [])

    def test_harness_source_type_is_preserved_without_violating_ledger(self) -> None:
        result = self.curator.process_event(
            "u1",
            {"event_id": "harness-1", "source_type": "codex", "text": "MCP is a protocol."},
        )
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["evidence"][0]["source_type"], "chat")
        payload = result["evidence"][0]["payload_json"]
        self.assertIn("adapter_source_type", payload)
