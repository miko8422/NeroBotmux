"""CLI for the local human-RSI knowledge bank."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from service.core import KnowledgeBankService
from service.curator import Curator, TranscriptIngestor
from service.db import Database
from service.learning import LearningRuntime


def emit(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hrsi", description="Human-RSI knowledge bank")
    parser.add_argument("--db", default=None, help="SQLite database path")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="initialize the database")
    p.set_defaults(handler=lambda s, a: {"status": "ok", "database": str(s.db.path)})

    p = sub.add_parser("add-user")
    p.add_argument("display_name")
    p.add_argument("--user-id")
    p.set_defaults(handler=lambda s, a: s.create_user(a.display_name, a.user_id))

    p = sub.add_parser("add-concept")
    p.add_argument("concept_id")
    p.add_argument("canonical_term")
    p.add_argument("domain")
    p.add_argument("--scope-statement")
    p.add_argument("--reference-uri")
    p.add_argument("--alias", action="append", default=[])
    p.set_defaults(handler=lambda s, a: s.upsert_concept(a.concept_id, a.canonical_term, a.domain, a.scope_statement, a.reference_uri, a.alias))

    p = sub.add_parser("start-session")
    p.add_argument("user_id")
    p.add_argument("harness")
    p.add_argument("--provider")
    p.add_argument("--model")
    p.add_argument("--external-session-id")
    p.add_argument("--project-scope")
    p.add_argument("--capture-mode", default="evidence_only")
    p.set_defaults(handler=lambda s, a: s.start_session(a.user_id, a.harness, a.provider, a.model, a.external_session_id, a.project_scope, a.capture_mode))

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(handler=lambda s, a: s.search_concepts(a.query, a.limit))

    p = sub.add_parser("context")
    p.add_argument("user_id")
    p.add_argument("topic")
    p.add_argument("--budget", type=int, default=8)
    p.set_defaults(handler=lambda s, a: s.get_context(a.user_id, a.topic, a.budget))

    p = sub.add_parser("state", help="query a user's approved mastery state")
    p.add_argument("user_id")
    p.add_argument("concept_id")
    p.set_defaults(handler=lambda s, a: s.get_state(a.user_id, a.concept_id))

    p = sub.add_parser("plan")
    p.add_argument("user_id")
    p.add_argument("topic")
    p.add_argument("--limit", type=int, default=5)
    p.set_defaults(handler=lambda s, a: LearningRuntime(s).learning_plan(a.user_id, a.topic, a.limit))

    p = sub.add_parser("probe")
    p.add_argument("user_id")
    p.add_argument("concept_id")
    p.set_defaults(handler=lambda s, a: s.run_probe(a.user_id, a.concept_id))

    p = sub.add_parser("dashboard")
    p.add_argument("user_id")
    p.set_defaults(handler=lambda s, a: s.dashboard_summary(a.user_id))

    p = sub.add_parser("reviews")
    p.add_argument("user_id")
    p.set_defaults(handler=lambda s, a: s.list_review_queue(a.user_id))

    p = sub.add_parser("complete-review")
    p.add_argument("review_id")
    p.set_defaults(handler=lambda s, a: s.complete_review(a.review_id))

    p = sub.add_parser("curate", help="extract evidence and create reviewable proposals from a transcript")
    p.add_argument("user_id")
    p.add_argument("--input", required=True, type=Path, help="JSON or JSONL transcript file, or - for stdin")
    p.add_argument("--dry-run", action="store_true", help="extract without writing evidence or proposals")
    def curate_handler(s, a):
        if str(a.input) == "-":
            raw = sys.stdin.read()
        else:
            raw = a.input.read_text(encoding="utf-8")
        try:
            transcript = json.loads(raw)
        except json.JSONDecodeError:
            # JSONL is useful for large adapter exports and keeps one bad line
            # visible as a clear command error rather than silently dropping it.
            records = []
            for line_number, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid JSON on line {line_number}: {exc.msg}") from exc
            transcript = records
        return TranscriptIngestor(Curator(s)).ingest(a.user_id, transcript, dry_run=a.dry_run)
    p.set_defaults(handler=curate_handler)

    p = sub.add_parser("record-evidence")
    p.add_argument("user_id")
    p.add_argument("concept_id")
    p.add_argument("evidence_type")
    p.add_argument("--source-type", default="manual")
    p.add_argument("--excerpt")
    p.add_argument("--session-id")
    p.add_argument("--event-id")
    p.add_argument("--confidence", type=float)
    p.set_defaults(handler=lambda s, a: s.record_evidence(a.user_id, a.concept_id, a.source_type, a.evidence_type, a.excerpt, a.session_id, event_id=a.event_id, confidence=a.confidence))

    p = sub.add_parser("propose")
    p.add_argument("user_id")
    p.add_argument("concept_id")
    p.add_argument("proposed_level")
    p.add_argument("reason")
    p.add_argument("--confidence", type=float, default=0.8)
    p.add_argument("--evidence-id", action="append", default=[])
    p.add_argument("--user-override", action="store_true")
    p.set_defaults(handler=lambda s, a: s.propose_update(a.user_id, a.concept_id, a.proposed_level, a.confidence, a.reason, a.evidence_id, user_override=a.user_override))

    p = sub.add_parser("approve")
    p.add_argument("proposal_id")
    p.add_argument("--note")
    p.set_defaults(handler=lambda s, a: s.approve_update(a.proposal_id, a.note))

    p = sub.add_parser("reject")
    p.add_argument("proposal_id")
    p.add_argument("--note")
    p.set_defaults(handler=lambda s, a: s.reject_update(a.proposal_id, a.note))

    p = sub.add_parser("proposals")
    p.add_argument("user_id")
    p.add_argument("--status", default="pending")
    p.set_defaults(handler=lambda s, a: s.list_proposals(a.user_id, a.status))

    p = sub.add_parser("export")
    p.add_argument("user_id")
    p.add_argument("--output", type=Path)
    def export_handler(s, a):
        if a.output:
            return {"path": str(s.export_to_file(a.user_id, a.output))}
        return s.export_bank(a.user_id)
    p.set_defaults(handler=export_handler)

    p = sub.add_parser("delete-user-data")
    p.add_argument("user_id")
    p.set_defaults(handler=lambda s, a: s.delete_user_data(a.user_id) or {"status": "deleted", "user_id": a.user_id})

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db = Database(args.db) if args.db else Database()
    service = KnowledgeBankService(db)
    runtime = LearningRuntime(service)
    try:
        result = args.handler(service, args)
        emit(result)
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
