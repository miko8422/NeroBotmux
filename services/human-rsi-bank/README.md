# Human-RSI Knowledge Bank

A provider-neutral, local-first knowledge bank for tracking a user's understanding of LLM and Agent engineering. The bank stores concepts, atomic skill rubrics, evidence, misconceptions, reviewable proposals, and approved competency state. It is designed to work beside Codex, Claude Code, Antigravity, or another harness through the same API, CLI, or MCP contract.

## Current release

The repository contains the Phase 0 plan, Phase 1 local service, and the Phase 2 deterministic curator path.

- SQLite schema with migrations and foreign-key constraints
- Versioned LLM/Agent seed ontology with aliases, prerequisite edges, and skill rubrics
- Append-only evidence ledger with event/source-hash idempotency
- Conservative seven-level competency state
- Reviewable upward proposals with audit records
- Misconception tracking and low-confidence probe queue
- Provider-neutral transcript normalization for JSON, JSONL, and harness message shapes
- Deterministic concept/evidence extraction that never treats assistant output as user mastery
- Adaptive context packs and prerequisite-aware learning plans
- FastAPI routes, a JSON CLI, a small local dashboard, and an optional MCP server
- Export, import, and user-data deletion

The deterministic curator is an explicit baseline. It is intentionally replaceable by a model-backed extractor after the evidence contract and approval policy have been validated.

## Quick start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'

python3 scripts/seed_ontology.py --db ./data/bank.sqlite3
python3 -m adapters.cli.main --db ./data/bank.sqlite3 add-user "My User" --user-id local-user
python3 -m service.api.app
```

Open `http://127.0.0.1:8000/ui/` for the local dashboard. Open `/docs` for the HTTP contract.

For MCP support, install the optional dependency and run the stdio server through the harness configuration.

```bash
pip install -e '.[mcp]'
HRSI_DB_PATH=./data/bank.sqlite3 HRSI_USER_ID=local-user python3 -m adapters.mcp.server
```

`start.sh` starts the HTTP service using `./data/bank.sqlite3` unless `HRSI_DB_PATH` is set.

## CLI examples

```bash
python3 -m adapters.cli.main --db ./data/bank.sqlite3 search "KV cache"
python3 -m adapters.cli.main --db ./data/bank.sqlite3 context local-user "KV cache"
python3 -m adapters.cli.main --db ./data/bank.sqlite3 plan local-user "attention"
python3 -m adapters.cli.main --db ./data/bank.sqlite3 dashboard local-user
python3 -m adapters.cli.main --db ./data/bank.sqlite3 probe local-user llm.attention.kv_cache
python3 -m adapters.cli.main --db ./data/bank.sqlite3 reviews local-user
```

Curate a provider-neutral transcript. JSON wrappers with `messages` or `events`, JSON arrays, plain JSON objects, JSONL files, and stdin are supported.

```bash
python3 -m adapters.cli.main --db ./data/bank.sqlite3 curate local-user --input transcript.jsonl
python3 -m adapters.cli.main --db ./data/bank.sqlite3 curate local-user --input transcript.json --dry-run
cat transcript.jsonl | python3 -m adapters.cli.main --db ./data/bank.sqlite3 curate local-user --input -
```

The API equivalents are `POST /curator/process-event` and `POST /curator/process-transcript`.

## State and safety rules

- `unseen → encountered → recognized → can_explain → can_apply → can_transfer → mastered`
- Evidence is recorded separately from state.
- Upward changes are proposals until approved.
- News or passive mentions can support `encountered`; they cannot prove mastery.
- Assistant, tool, and system output is context only unless a caller explicitly supplies a user answer.
- Duplicate event IDs and source hashes are safe to replay.
- Raw transcripts are not persisted by the core. The transcript adapter normalizes input and stores only extracted evidence metadata unless an adapter explicitly chooses another capture policy.
- The bank is scoped to LLM and Agent engineering. The seed ontology is a starter catalog, not an encyclopedia.

## Repository map

- `goal.md` describes the product goal and constraints.
- `PROJECT_GRAPH.md` shows the runtime and authority boundaries.
- `PHASE_0_TECHNICAL_PLAN.md` records the read-only implementation plan.
- `service/db/` contains SQLite schema, initialization, and migration code.
- `service/core/` contains the authoritative service and state policy calls.
- `service/curator/` contains extraction, transcript normalization, proposals, and misconception handling.
- `service/learning/` contains context and learning-plan runtime behavior.
- `service/api/` contains the FastAPI surface.
- `adapters/` contains the CLI, MCP server, and harness guidance.
- `ontology/` contains the versioned starter vocabulary.
- `dashboard/` contains the static local dashboard.
- `tests/` contains contract and behavior tests.
- `TECHNICAL_REPORT.md` is the review-oriented repository report.

## Testing

```bash
python3 -m pytest -q
python3 -m unittest discover -s tests -v
```

The current test environment emits a non-blocking Starlette warning because its installed TestClient uses the legacy `httpx` compatibility path. It does not affect the application runtime.

## Deliberate extension points

The relational schema remains the authority when a hosted deployment is needed. PostgreSQL, `pgvector`, authentication, background workers, model-backed extraction, redaction, and multi-device synchronization are later extensions. They are not silently enabled in this local release.
