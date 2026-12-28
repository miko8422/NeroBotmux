"""Portable MCP server exposing the provider-neutral learning context service."""
from __future__ import annotations
import os
from typing import Any
from mcp.server.fastmcp import FastMCP
from service.core import KnowledgeBankService
from service.db import Database
from service.learning import LearningRuntime
from service.curator import Curator, TranscriptIngestor

def build_server():
    db = Database(os.environ.get("HRSI_DB_PATH"))
    service = KnowledgeBankService(db)
    runtime = LearningRuntime(service)
    curator = Curator(service)
    ingestor = TranscriptIngestor(curator)
    mcp = FastMCP("human-rsi-bank", instructions="Retrieve and update approved LLM and Agent competency state. Never infer mastery from passive agreement.")
    default_user = os.environ.get("HRSI_USER_ID", "local-user")
    def user(value: str | None) -> str:
        return value or default_user
    @mcp.tool()
    def get_context(topic: str, budget: int = 8, user_id: str | None = None) -> dict[str, Any]:
        """Return compact competency context for a topic."""
        return runtime.context(user(user_id), topic, budget)
    @mcp.tool()
    def search_concepts(query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search the canonical concept ontology."""
        return service.search_concepts(query, limit)
    @mcp.tool()
    def learning_plan(topic: str, limit: int = 5, user_id: str | None = None) -> dict[str, Any]:
        """Create a topic-scoped adaptive learning plan."""
        return runtime.learning_plan(user(user_id), topic, limit)
    @mcp.tool()
    def record_evidence(concept_id: str, evidence_type: str, source_type: str = "chat", excerpt: str | None = None, session_id: str | None = None, user_id: str | None = None) -> dict[str, Any]:
        """Record an observation without changing mastery state."""
        return service.record_evidence(user(user_id), concept_id, source_type, evidence_type, excerpt, session_id=session_id)
    @mcp.tool()
    def propose_update(concept_id: str, proposed_level: str, reason: str, evidence_ids: list[str] | None = None, confidence: float = 0.7, user_id: str | None = None) -> dict[str, Any]:
        """Create a reviewable competency-state proposal."""
        return service.propose_update(user(user_id), concept_id, proposed_level, confidence, reason, evidence_ids or [])
    @mcp.tool()
    def curate_event(event: dict[str, Any], user_id: str | None = None, dry_run: bool = False) -> dict[str, Any]:
        """Extract user-grounded evidence from one normalized event."""
        return curator.process_event(user(user_id), event, dry_run=dry_run)

    @mcp.tool()
    def curate_transcript(transcript: Any, user_id: str | None = None, dry_run: bool = False) -> list[dict[str, Any]]:
        """Normalize and curate a transcript without storing raw text."""
        return ingestor.ingest(user(user_id), transcript, dry_run=dry_run)

    @mcp.tool()
    def approve_update(proposal_id: str, note: str | None = None) -> dict[str, Any]:
        """Approve a pending state proposal."""
        return service.approve_update(proposal_id, note)
    @mcp.tool()
    def list_reviews(user_id: str | None = None) -> list[dict[str, Any]]:
        """List pending review items."""
        return service.list_review_queue(user(user_id))
    @mcp.tool()
    def dashboard_summary(user_id: str | None = None) -> dict[str, Any]:
        """Return competency and review counts."""
        return service.dashboard_summary(user(user_id))
    return mcp, db, service, runtime

mcp, _db, _service, _runtime = build_server()
if __name__ == "__main__":
    mcp.run("stdio")
