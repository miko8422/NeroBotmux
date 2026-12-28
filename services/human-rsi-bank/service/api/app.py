"""FastAPI HTTP surface for the knowledge bank."""
from __future__ import annotations

import json
import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from service.core import KnowledgeBankService
from service.curator import Curator, TranscriptIngestor
from service.db import DEFAULT_DB_PATH, Database
from service.learning import LearningRuntime


def create_app(db_path: str | None = None) -> FastAPI:
    db = Database(db_path or os.environ.get("HRSI_DB_PATH", str(DEFAULT_DB_PATH)))
    service = KnowledgeBankService(db)
    runtime = LearningRuntime(service)
    curator = Curator(service)
    transcript_ingestor = TranscriptIngestor(curator)
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            db.close()

    app = FastAPI(title="Human-RSI Knowledge Bank", version="0.1.0", lifespan=lifespan)
    app.state.db = db
    dashboard_path = Path(__file__).resolve().parents[2] / "dashboard"
    if dashboard_path.exists():
        app.mount("/ui", StaticFiles(directory=str(dashboard_path), html=True), name="dashboard")
    app.state.service = service

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "human-rsi-bank", "schema_version": 1}

    @app.post("/users")
    def create_user(body: UserCreate) -> dict[str, Any]:
        try:
            return service.create_user(body.display_name, body.user_id, body.settings)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/users/{user_id}")
    def get_user(user_id: str) -> dict[str, Any]:
        result = service.get_user(user_id)
        if result is None:
            raise HTTPException(status_code=404, detail="user not found")
        return result

    @app.post("/concepts")
    def create_concept(body: ConceptCreate) -> dict[str, Any]:
        try:
            return service.upsert_concept(body.concept_id, body.canonical_term, body.domain, body.scope_statement, body.reference_uri, body.aliases)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/concepts/search")
    def search_concepts(q: str = Query(..., min_length=1), limit: int = Query(20, ge=1, le=100)) -> list[dict[str, Any]]:
        return service.search_concepts(q, limit)

    @app.post("/sessions")
    def start_session(body: SessionCreate) -> dict[str, Any]:
        try:
            return service.start_session(body.user_id, body.harness, body.provider, body.model, body.external_session_id, body.project_scope, body.capture_mode)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/evidence")
    def record_evidence(body: EvidenceCreate) -> dict[str, Any]:
        try:
            return service.record_evidence(**body.model_dump())
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/curator/process-event")
    def process_curator_event(body: CuratorEvent) -> dict[str, Any]:
        """Extract evidence from one provider-neutral event."""
        try:
            return curator.process_event(body.user_id, body.event, body.dry_run)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/curator/process-transcript")
    def process_curator_transcript(body: CuratorTranscript) -> dict[str, Any]:
        """Normalize and process a transcript from any harness."""
        try:
            results = transcript_ingestor.ingest(body.user_id, body.transcript, body.dry_run)
            return {"user_id": body.user_id, "events": results, "count": len(results), "dry_run": body.dry_run}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/proposals")
    def propose(body: ProposalCreate) -> dict[str, Any]:
        try:
            return service.propose_update(**body.model_dump())
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/proposals/{user_id}")
    def proposals(user_id: str, status: str = "pending") -> list[dict[str, Any]]:
        try:
            return service.list_proposals(user_id, status)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/proposals/{proposal_id}/approve")
    def approve(proposal_id: str, body: ReviewBody | None = None) -> dict[str, Any]:
        try:
            return service.approve_update(proposal_id, body.note if body else None, body.actor_id if body else "local-user")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/proposals/{proposal_id}/reject")
    def reject(proposal_id: str, body: ReviewBody | None = None) -> dict[str, Any]:
        try:
            return service.reject_update(proposal_id, body.note if body else None, body.actor_id if body else "local-user")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/context/{user_id}")
    def context(user_id: str, topic: str = Query(..., min_length=1), budget: int = Query(8, ge=1, le=100)) -> dict[str, Any]:
        try:
            return service.get_context(user_id, topic, budget)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/learning-plan/{user_id}")
    def learning_plan(user_id: str, topic: str = Query(..., min_length=1), limit: int = Query(5, ge=1, le=50)) -> dict[str, Any]:
        try:
            return runtime.learning_plan(user_id, topic, limit)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/dashboard/{user_id}")
    def dashboard(user_id: str) -> dict[str, Any]:
        try:
            return service.dashboard_summary(user_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/probe/{user_id}/{concept_id:path}")
    def probe(user_id: str, concept_id: str) -> dict[str, Any]:
        try:
            return service.run_probe(user_id, concept_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/state/{user_id}/{concept_id:path}")
    def state(user_id: str, concept_id: str) -> dict[str, Any]:
        try:
            return service.get_state(user_id, concept_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/history/{user_id}")
    def history(user_id: str, concept_id: str | None = None) -> list[dict[str, Any]]:
        try:
            return service.get_state_history(user_id, concept_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/reviews/{user_id}")
    def reviews(user_id: str) -> list[dict[str, Any]]:
        try:
            return service.list_review_queue(user_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/reviews/{review_id}/complete")
    def complete_review(review_id: str) -> dict[str, Any]:
        try:
            return service.complete_review(review_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/export/{user_id}")
    def export(user_id: str) -> dict[str, Any]:
        try:
            return service.export_bank(user_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/users/{user_id}/data")
    def delete_data(user_id: str) -> dict[str, str]:
        try:
            service.delete_user_data(user_id)
            return {"status": "deleted", "user_id": user_id}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app


class UserCreate(BaseModel):
    display_name: str = Field(min_length=1)
    user_id: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class ConceptCreate(BaseModel):
    concept_id: str
    canonical_term: str
    domain: str
    scope_statement: str | None = None
    reference_uri: str | None = None
    aliases: list[str] = Field(default_factory=list)


class SessionCreate(BaseModel):
    user_id: str
    harness: str
    provider: str | None = None
    model: str | None = None
    external_session_id: str | None = None
    project_scope: str | None = None
    capture_mode: str = "evidence_only"


class EvidenceCreate(BaseModel):
    user_id: str
    concept_id: str
    source_type: str
    evidence_type: str
    excerpt: str | None = None
    session_id: str | None = None
    source_ref: str | None = None
    score: float | None = None
    confidence: float | None = None
    evaluator_model: str | None = None
    evaluator_version: str | None = None
    event_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class CuratorEvent(BaseModel):
    user_id: str
    event: dict[str, Any]
    dry_run: bool = False


class CuratorTranscript(BaseModel):
    user_id: str
    transcript: Any
    dry_run: bool = False


class ProposalCreate(BaseModel):
    user_id: str
    concept_id: str
    proposed_level: str
    proposed_confidence: float = Field(ge=0, le=1)
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    evaluator_model: str | None = None
    evaluator_version: str | None = None
    requires_probe: bool = False
    user_override: bool = False


class ReviewBody(BaseModel):
    note: str | None = None
    actor_id: str = "local-user"


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("service.api.app:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), reload=False)
