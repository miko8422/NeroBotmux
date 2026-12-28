# Human-RSI Knowledge Bank Technical Report

## Report purpose

This report describes the repository after the Phase 0 plan, the Phase 1 local service, and the Phase 2 deterministic curation baseline. It is written for architecture review, implementation review, and planning the next production increment.

The source contracts are `goal.md`, `PROJECT_GRAPH.md`, and `PHASE_0_TECHNICAL_PLAN.md`.

## Executive summary

The repository now provides a provider-neutral learning-state service for LLM and Agent engineering. SQLite is the local authority. A user concept state is changed only through a reviewable proposal or an explicit user override. Conversations can be normalized from common harness message shapes, but the core stores extracted evidence metadata rather than raw transcripts.

The implementation is deliberately local-first. It is useful for a single user, a single machine, and adapter experiments. The contracts are designed so Codex, Claude Code, Antigravity, and other harnesses can all use the same context, evidence, proposal, and review operations.

## Current implementation map

```text
human-rsi-bank/
├── goal.md
├── PROJECT_GRAPH.md
├── PHASE_0_TECHNICAL_PLAN.md
├── TECHNICAL_REPORT.md
├── README.md
├── pyproject.toml
├── start.sh
├── migrations/001_initial.sql
├── ontology/concepts.json
├── ontology/README.md
├── scripts/seed_ontology.py
├── service/
│   ├── api/app.py
│   ├── core/service.py
│   ├── curator/{extractor,engine,transcript}.py
│   ├── db/{schema,database,migrate}.py
│   ├── learning/runtime.py
│   ├── policies/update_policy.py
│   └── retrieval/context.py
├── adapters/
│   ├── cli/main.py
│   ├── mcp/server.py
│   ├── codex/AGENTS.md
│   ├── claude_code/CLAUDE.md
│   └── antigravity/README.md
├── dashboard/index.html
└── tests/
```

## Architecture

### Runtime path

```text
Harness adapter
    ↓
CLI, HTTP, MCP, or wrapper
    ↓
Transcript normalization
    ↓
Deterministic curator
    ↓
Evidence ledger and reviewable proposal
    ↓
Human approval or probe
    ↓
Approved competency state
    ↓
Context pack and learning plan
```

`KnowledgeBankService` owns database operations and policy checks. `Curator` owns concept matching and proposal creation. `LearningRuntime` turns approved state into context and next actions. Adapters do not own competency state.

### Authority model

The bank is authoritative for the user's LLM and Agent learning state. Native harness memory can retain operational preferences such as preferred response style or project conventions. It does not replace the bank's evidence, proposals, approvals, or audit history.

### Privacy model

The core accepts normalized events and stores extracted evidence. Raw transcripts are not captured automatically. `capture_mode`, `source_ref`, session scope, export, and deletion operations provide explicit control points for a future adapter that needs a different retention policy.

## Database report

### Storage behavior

The default database path is `~/.human-rsi-bank/bank.sqlite3`. `HRSI_DB_PATH` and the CLI `--db` option override it.

The SQLite layer enables foreign keys, a busy timeout, WAL mode for file-backed databases, dictionary-like rows, and transaction rollback on failure. The checked-in migration is `migrations/001_initial.sql`. The migration runner records applied versions in `schema_migrations`.

### Tables

| Area | Tables |
|---|---|
| Identity | `users`, `sessions` |
| Ontology | `concepts`, `concept_aliases`, `concept_edges`, `atomic_skills` |
| Learning state | `user_concept_state`, `misconceptions`, `review_queue` |
| Evidence and governance | `evidence_events`, `state_proposals`, `audit_log` |
| Search and migrations | `concept_fts`, `schema_migrations` |

The relational model remains suitable for a later PostgreSQL migration. `pgvector` can become an optional retrieval index while the relational tables remain authoritative.

### Ontology seed

`ontology/concepts.json` contains 130 LLM, Agent, and deployment concepts, 27 prerequisite edges, and 154 atomic skill rubrics. The seed is intentionally a vocabulary and skill map. It does not attempt to reproduce full explanations in the database.

Run the loader with:

```bash
python3 scripts/seed_ontology.py --db ./data/bank.sqlite3
```

The loader upserts concepts, aliases, edges, and skill versions, so replaying it is safe.

## State and policy report

The competency progression is:

```text
unseen → encountered → recognized → can_explain → can_apply → can_transfer → mastered
```

Evidence and state are separate records. An evidence event may support a proposal. Approval materializes state and writes an audit record. Rejection leaves state unchanged.

The policy recognizes these evidence categories.

- `mention` supports initial encounter
- `question` supports recognition
- `correct_explanation` supports explanation
- `application` supports application
- `comparison` and `diagnosis` support applied understanding
- `transfer` supports transfer
- `teaching` can support mastery after review
- `incorrect_explanation` creates a misconception and a review item

News mentions and passive exposure do not establish mastery. Assistant, tool, and system output are excluded from user evidence unless an adapter explicitly labels a user answer.

Events are replay-safe through event IDs and source hashes. The curator also avoids duplicate misconception records for a replayed incorrect event.

## Curator and transcript report

`service/curator/transcript.py` normalizes mappings, JSON, JSONL-shaped lists, wrapper objects with `messages` or `events`, and common role labels. It keeps provider-specific fields in payload metadata and makes user-authored text explicit.

`service/curator/extractor.py` is a deterministic baseline. It matches canonical terms, concept IDs, and aliases in the seeded ontology. It classifies evidence from explicit fields, event types, source types, and simple question or answer signals.

`service/curator/engine.py` writes evidence and creates pending proposals. It never approves a transition. Unknown provider source names are mapped to the ledger's stable source types while preserving the original adapter source name in payload metadata.

This baseline is intentionally replaceable. A model-backed extractor should implement the same candidate contract, carry evaluator version metadata, and retain the approval boundary.

## Learning runtime report

`service/learning/runtime.py` provides:

- Compact topic context with state, confidence, prerequisites, misconceptions, and probes
- Adaptive action selection based on level and confidence
- Topic-scoped learning plans
- Review queue retrieval and completion
- Dashboard summaries for the local UI

The dashboard at `/ui/` is a small static page that reads the dashboard, context, and learning-plan routes. It is an inspection surface, not a multi-user administration system.

## HTTP API report

`service/api/app.py` exposes these routes.

| Route | Purpose |
|---|---|
| `GET /health` | Service health and schema version |
| `POST /users` and `GET /users/{user_id}` | User lifecycle |
| `POST /concepts` and `GET /concepts/search` | Ontology writes and search |
| `POST /sessions` | Harness session metadata |
| `POST /evidence` | Manual evidence recording |
| `POST /curator/process-event` | Curate one normalized event |
| `POST /curator/process-transcript` | Normalize and curate a transcript |
| `POST /proposals` and `GET /proposals/{user_id}` | Proposal lifecycle |
| `POST /proposals/{id}/approve` | Approve a state proposal |
| `POST /proposals/{id}/reject` | Reject a state proposal |
| `GET /context/{user_id}` | Retrieve a context pack |
| `GET /probe/{user_id}/{concept_id}` | Generate a user-facing verification probe |
| `GET /learning-plan/{user_id}` | Retrieve adaptive learning steps |
| `GET /dashboard/{user_id}` | Retrieve counts and state summary |
| `GET /state/{user_id}/{concept_id}` | Read one concept state |
| `GET /history/{user_id}` | Read audit history |
| `GET /reviews/{user_id}` | Read pending review items |
| `POST /reviews/{id}/complete` | Complete a review item |
| `GET /export/{user_id}` | Export user-scoped bank data |
| `DELETE /users/{user_id}/data` | Delete user-scoped learning data |
| `GET /ui/` | Static local dashboard |

The local API has no authentication. It should remain bound to localhost until an authorization layer is added.

## CLI and adapter report

The CLI entrypoint is `python3 -m adapters.cli.main` or the installed `hrsi` command. It emits JSON and returns a nonzero status on failure.

The CLI supports initialization, user and concept creation, session creation, search, context, learning plans, dashboard summaries, review operations, manual evidence, proposals, approvals, rejection, export, deletion, and transcript curation.

The CLI supports a read-only `probe` command that returns the next question for a concept. The `curate` command accepts JSON, JSONL, stdin, transcript wrappers, and a dry-run mode.

The MCP server exposes provider-neutral tools for context, concept search, learning plans, evidence, proposals, approvals, reviews, dashboard summaries, and curator operations. MCP is optional in `pyproject.toml` because the local SQLite and HTTP paths do not require it.

Harness guidance files describe the intended integration behavior. They instruct adapters to retrieve context before teaching, ground evidence in user-authored text, and keep approval visible.

## Test report

The repository currently has 26 passing tests.

Coverage includes:

- Schema and one-time migration behavior
- Concept and edge contracts
- Evidence idempotency
- News exposure limits
- Correct and incorrect explanation handling
- Misconception and review idempotency
- Session project ownership
- Context and prerequisite retrieval
- State history, export, import, and deletion
- Adaptive curator and transcript role handling
- API event and transcript endpoints
- CLI initialization and JSONL curation
- Ontology seed idempotency and domain scope

Run both suites with:

```bash
python3 -m pytest -q
python3 -m unittest discover -s tests -v
```

The current environment emits a non-blocking Starlette warning because its installed TestClient uses a legacy `httpx` compatibility path.

## Security and privacy review

Implemented safeguards include local-first storage, explicit session capture modes, project scope fields, foreign-key constraints, idempotent replay, user export, user-data deletion, and audit entries for proposal decisions and deletion.

Before hosted or multi-user use, add authentication, authorization, encrypted storage, secret redaction, request size limits, rate limits, audit access controls, secure transcript references, and cross-project checks at every adapter boundary.

The current extractor is lexical and deterministic. It can miss paraphrases, misclassify ambiguous text, and overmatch short terms. A model-backed extractor needs evaluation data, versioned prompts, confidence calibration, and a review policy before it can become the default.

## Decisions made for this release

- The core uses standard-library `sqlite3` to keep the local MVP easy to run and migration-friendly.
- FastAPI is optional at the architectural level but included as the local HTTP surface.
- SQLite remains the authority while PostgreSQL and `pgvector` stay extension points.
- The curator proposes state updates and preserves human approval as the default gate.
- The starter ontology is scoped to LLM and Agent engineering with a small deployment vocabulary that supports those topics.
- The deterministic extractor is shipped as a safe baseline rather than assuming a model evaluator is reliable enough for autonomous mastery updates.

## Recommended review order

1. Review `goal.md` and the authority boundaries in `PROJECT_GRAPH.md`.
2. Review `service/db/schema.py` and `migrations/001_initial.sql`.
3. Review `service/policies/update_policy.py` and `service/core/service.py`.
4. Review the transcript normalization and curator tests.
5. Review the adapter contracts and MCP server.
6. Run the seed, CLI, HTTP, dashboard, and test commands from `README.md`.
7. Decide whether the next increment should prioritize model-backed extraction, authentication, or hosted synchronization.

## Final assessment

This repository is a complete local implementation of the planned knowledge-bank core and a conservative Phase 2 curation baseline. It is ready for review and harness integration experiments. Production use requires the security, calibration, and synchronization work listed above.
