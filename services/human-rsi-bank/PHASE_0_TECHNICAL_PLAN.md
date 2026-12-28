# Phase 0 Technical Plan

## Project

LLM and Agent Human-RSI Knowledge Bank

## Plan status

Read-only technical plan. This document is the only planned file change in Phase 0 planning.

No database, migration, service, adapter, dashboard, or ontology implementation files should be created until this plan is reviewed and approved.

## Source documents

- `goal.md`
- `PROJECT_GRAPH.md`

## Phase 0 objective

Define an implementation-ready contract for a provider-neutral learning system that records and serves the user's LLM and Agent competency state across Codex, Claude Code, Antigravity, and other harnesses.

Phase 0 must resolve the following before implementation begins:

1. What the authoritative knowledge bank stores
2. How user competency is represented
3. How evidence is captured and evaluated
4. How mastery updates are proposed and approved
5. How every harness exchanges context and events
6. Which data is private, exportable, deletable, or excluded
7. How the first ontology is seeded and maintained
8. How the first implementation will be verified

## Architectural decision

Build one local-first learning-context service with three access surfaces:

- REST or JSON API
- MCP server
- CLI

The service owns the canonical ontology, evidence ledger, state proposals, approvals, and current user state.

Claude Code, Codex, Antigravity, and future harnesses are adapters. Their native memory files remain useful for operational preferences and adapter instructions. They are not authoritative for competency state.

## Phase 0 boundary

### Included in this plan

- Database design
- Ontology design
- Mastery-state model
- Evidence model
- Update policy
- Privacy model
- Event envelope
- Adapter contract
- Context-pack contract
- Review workflow
- Acceptance tests
- Phase 1 implementation sequence

### Excluded from this plan

- Production code
- Database migrations
- Seed data files
- MCP server implementation
- Harness hook scripts
- Dashboard implementation
- Model fine-tuning
- Hosted synchronization
- Automatic mastery promotion

## Proposed implementation baseline

The implementation baseline for Phase 1 is:

- Python 3.12 or later
- FastAPI for the local HTTP service
- SQLAlchemy 2.x or SQLModel
- SQLite
- SQLite FTS5 for lexical search
- Pydantic models for API contracts
- Alembic or an equivalent migration tool
- A stdio MCP server
- A small command-line client
- pytest for contract and state-transition tests

This stack is a proposal for Phase 1. It can be changed during review, but changing it should not change the provider-neutral contracts in this plan.

## Database strategy

### Phase 1

Use SQLite as the authoritative local database.

Use relational tables for concepts, edges, state, evidence, proposals, and audit records. Use JSON columns only for flexible metadata that does not need relational filtering.

Use FTS5 for searching concept names, aliases, references, and approved evidence excerpts.

Do not use a vector database as the system of record.

### Later migration

Move to PostgreSQL when multi-device synchronization, multiple users, hosted workers, or concurrent remote access becomes necessary.

Add `pgvector` only as a secondary index for semantic retrieval of concepts and evidence. It must not replace relational state, prerequisite edges, approvals, or the evidence ledger.

### Raw transcript storage

Raw transcripts should not be stored in the competency tables.

The default design stores:

- An encrypted or access-controlled transcript reference
- A short evidence excerpt when necessary
- A source hash for deduplication
- The originating harness and session identifiers

Raw transcript capture is opt-in. A user can disable it, delete it, or retain only extracted evidence.

## Knowledge-bank model

The bank contains four related layers.

### 1. Concept ontology

Stable concept identities and relationships.

Each concept has:

- Stable `concept_id`
- Canonical term
- Aliases
- Domain
- Short scope statement
- Canonical reference URIs
- Ontology version
- Active or deprecated status

Supported edge types:

- `prerequisite`
- `part_of`
- `related`
- `contrast`
- `supersedes`

### 2. Atomic skills

Observable abilities associated with a concept.

Initial skill types:

- `recognize`
- `explain`
- `apply`
- `compare`
- `diagnose`
- `transfer`
- `teach`

An atomic skill contains a short rubric and references. It does not contain a long tutorial.

### 3. User competency state

The current approved projection of the user's understanding.

Initial level progression:

```text
unseen -> encountered -> recognized -> can_explain -> can_apply -> can_transfer -> mastered
```

A level is separate from confidence, recency, desired depth, and user override.

### 4. Evidence and decisions

An append-only ledger records observations. A proposal records a possible state change. An approval or rejection records the user's decision.

The system must be able to answer:

- Why is this concept at its current level?
- Which evidence supported the level?
- Which model evaluated the evidence?
- Did the user approve the update?
- What changed over time?
- What should be reviewed next?

## Proposed relational schema

### `users`

Purpose: single-user identity now, extensible to multiple users later.

Important fields:

- `id`
- `display_name`
- `created_at`
- `updated_at`
- `settings_json`

### `sessions`

Purpose: identify one conversation or learning session.

Important fields:

- `id`
- `user_id`
- `harness`
- `provider`
- `model`
- `external_session_id`
- `project_scope`
- `started_at`
- `ended_at`
- `capture_mode`
- `source_hash`

Constraints:

- `user_id` must reference `users`
- `(harness, external_session_id)` should be unique when the external ID exists
- `capture_mode` must be one of `none`, `metadata_only`, `evidence_only`, or `full_opt_in`

### `concepts`

Purpose: canonical ontology nodes.

Important fields:

- `id`
- `concept_id`
- `canonical_term`
- `domain`
- `scope_statement`
- `reference_uri`
- `ontology_version`
- `status`
- `created_at`
- `updated_at`

Constraints:

- `concept_id` must be globally unique
- `domain` must be one of the allowed Phase 0 domains
- Deprecated concepts must remain addressable for historical evidence

### `concept_aliases`

Purpose: map abbreviations, alternate spellings, and product-specific names to a canonical concept.

Important fields:

- `id`
- `concept_id`
- `alias`
- `alias_type`

### `concept_edges`

Purpose: prerequisite and ontology relationships.

Important fields:

- `id`
- `from_concept_id`
- `to_concept_id`
- `edge_type`
- `weight`
- `source`
- `created_at`

Constraints:

- Self-edges are rejected
- Duplicate edges are rejected
- Prerequisite cycles require a validation failure or explicit review

### `atomic_skills`

Purpose: define testable abilities.

Important fields:

- `id`
- `concept_id`
- `skill_type`
- `rubric`
- `reference_uri`
- `version`

### `user_concept_state`

Purpose: current approved user state.

Important fields:

- `id`
- `user_id`
- `concept_id`
- `level`
- `confidence`
- `desired_depth`
- `last_verified_at`
- `review_due_at`
- `user_override`
- `current_misconception_count`
- `state_version`
- `updated_at`

Constraints:

- One current row per `(user_id, concept_id)`
- `confidence` is between 0 and 1
- State changes must reference approved evidence or an explicit user override

### `evidence_events`

Purpose: immutable observations from sessions, news, quizzes, or manual review.

Important fields:

- `id`
- `user_id`
- `session_id`
- `concept_id`
- `source_type`
- `evidence_type`
- `excerpt`
- `source_ref`
- `source_hash`
- `evaluator_model`
- `evaluator_version`
- `score`
- `confidence`
- `created_at`

Initial `source_type` values:

- `chat`
- `news`
- `quiz`
- `manual`
- `import`

Initial `evidence_type` values:

- `mention`
- `question`
- `correct_explanation`
- `incorrect_explanation`
- `application`
- `comparison`
- `transfer`
- `teaching`
- `correction`
- `forgetting`
- `explicit_user_override`

### `state_proposals`

Purpose: proposed changes before approval.

Important fields:

- `id`
- `user_id`
- `concept_id`
- `old_level`
- `proposed_level`
- `old_confidence`
- `proposed_confidence`
- `reason`
- `evidence_ids_json`
- `evaluator_model`
- `evaluator_version`
- `status`
- `requires_probe`
- `created_at`
- `reviewed_at`
- `review_note`

Initial `status` values:

- `pending`
- `approved`
- `rejected`
- `superseded`

### `misconceptions`

Purpose: track unstable or incorrect beliefs without erasing history.

Important fields:

- `id`
- `user_id`
- `concept_id`
- `statement`
- `status`
- `first_observed_at`
- `last_observed_at`
- `resolved_at`
- `evidence_ids_json`

### `review_queue`

Purpose: schedule probes, manual review, or spaced review.

Important fields:

- `id`
- `user_id`
- `concept_id`
- `reason`
- `priority`
- `due_at`
- `status`
- `created_at`
- `completed_at`

### `audit_log`

Purpose: immutable record of state-affecting actions.

Important fields:

- `id`
- `user_id`
- `actor_type`
- `actor_id`
- `action`
- `target_type`
- `target_id`
- `before_json`
- `after_json`
- `reason`
- `created_at`

## Evidence policy

### Evidence that can advance state

- A correct user explanation in the user's own words
- A correct application to a new example
- A correct comparison with a related concept
- A correct diagnosis of a failure
- Transfer to a different architecture or use case
- Accurate teaching of the concept
- An explicit manual user override

### Evidence that cannot independently establish mastery

- Passive exposure to a news item
- The user repeating the assistant's wording
- The user saying “yes” or “I understand” without a probe
- The assistant's explanation itself
- A single weak or ambiguous answer

### Suggested state rules

- News exposure normally creates `encountered`
- A relevant question can create `recognized` evidence
- A correct explanation can propose `can_explain`
- A correct application can propose `can_apply`
- Transfer or teaching evidence can propose `can_transfer` or `mastered`
- Contradictory evidence lowers confidence first and opens review
- Historical evidence is never deleted by a later correction

## Update protocol

The curator must never mutate `user_concept_state` directly.

The curator performs these steps:

1. Read new events and relevant ontology nodes.
2. Extract candidate concepts.
3. Classify evidence type.
4. Link evidence to atomic skills.
5. Estimate score and confidence.
6. Create a `state_proposal`.
7. Request a probe when evidence is insufficient or contradictory.
8. Wait for approval under the initial policy.
9. Commit the approved evidence and recompute state.
10. Write an audit record.

The first release uses human approval for every upward mastery transition. Low-risk exposure records may be auto-approved only after evaluation data demonstrates acceptable precision.

## Event envelope

Every adapter sends the same logical envelope.

```json
{
  "user_id": "local-user",
  "session_id": "sess_123",
  "harness": "codex",
  "provider": "openai",
  "model": "codex",
  "project": "human-rsi-bank",
  "turn_id": "turn_42",
  "event_type": "assistant_message",
  "content_ref": "transcript://sess_123/turn_42",
  "privacy_flags": {
    "contains_secrets": false,
    "capture_allowed": true
  },
  "timestamp": "2026-12-24T12:00:00Z"
}
```

Required adapter behavior:

- Preserve the external session ID when one exists
- Attach a stable event ID for exactly-once processing
- Retry safely after network or process failure
- Redact credentials and tokens before persistence
- Preserve project scope
- Report whether capture was metadata-only, evidence-only, or full opt-in

## Context-pack contract

The service returns a compact context pack for the current topic.

```json
{
  "schema_version": 1,
  "topic": "KV cache",
  "nodes": [
    {
      "concept_id": "llm.attention.kv_cache",
      "level": "can_apply",
      "confidence": 0.84,
      "prerequisites": ["llm.transformer.decode"],
      "misconceptions": [],
      "next_probe": "Explain how KV-cache memory scales with sequence length and batch size"
    }
  ],
  "response_policy": {
    "skip_levels": ["unseen", "encountered", "recognized"],
    "probe_if_uncertain": true,
    "prefer_transfer_examples": true
  }
}
```

The context service must support a token or byte budget. Retrieval must return the most relevant nodes first and must never return the entire bank by default.

## Service interface contract

The first interface specification should include these operations:

```text
start_session
get_context
search_concepts
record_event
record_evidence
propose_update
run_probe
list_review_queue
approve_update
reject_update
get_state_history
create_learning_plan
export_bank
import_bank
health_check
```

Each operation must define:

- Input schema
- Output schema
- Authentication or local authorization behavior
- Idempotency behavior
- Error codes
- Audit behavior
- Privacy behavior

## Adapter contract

Every harness adapter implements the following logical methods:

```text
start_session()
get_context(topic, budget)
inject_context(context)
capture_event(event)
flush_session()
health_check()
```

### Codex adapter

Primary path:

- MCP connection to the central service
- `AGENTS.md` instruction telling Codex when to call the service
- Lifecycle or plugin hook for session start and flush

Fallback path:

- Wrapper process around the Codex CLI
- Manual `lcs context` and `lcs flush` commands

### Claude Code adapter

Primary path:

- MCP connection to the central service
- `CLAUDE.md` adapter instructions
- Session start and compaction retrieval
- Stop or session-end evidence flush

Fallback path:

- Manual context pack file
- Explicit flush command

### Antigravity adapter

Primary path:

- Global or workspace MCP configuration
- Rules or skills describing the context protocol
- JSON lifecycle hooks for event capture

Fallback path:

- MCP-only retrieval
- Manual Markdown context pack

### Other harnesses

Use an API sidecar, SDK middleware, CLI wrapper, or manual context pack. The central service must not assume a particular model provider or transcript format.

## Initial ontology plan

The first ontology should contain approximately 200 concepts distributed across these domains:

| Domain | Target count | Representative areas |
|---|---:|---|
| LLM foundations | 20 | tokens, embeddings, logits, loss, context windows |
| Transformer and attention | 25 | attention, positional encoding, KV cache, GQA, MQA |
| Training and alignment | 20 | pretraining, SFT, RLHF, DPO, reward models |
| Inference and serving | 25 | batching, speculative decoding, scheduling, latency |
| Quantization and deployment | 15 | PTQ, QAT, GPTQ, AWQ, MLX, model formats |
| Retrieval and memory | 20 | RAG, chunking, reranking, memory scopes, compaction |
| Tool use and agent loops | 25 | function calling, planning, execution, verification |
| Protocols and interoperability | 15 | MCP, JSON schema, tool discovery, transport |
| Multi-agent orchestration | 15 | delegation, coordination, shared state, voting |
| Evaluation and safety | 20 | evals, calibration, permissions, sandboxing, red teaming |

Concept IDs should be stable and hierarchical, for example:

```text
llm.attention.kv_cache
llm.inference.speculative_decoding
agent.tool_use.mcp
agent.orchestration.delegation
agent.safety.permission_boundary
```

Phase 0 should define the ontology format and validation rules. It should not attempt to write the complete seed dataset during technical-plan review.

## Privacy and security policy

The first release is local-first and single-user.

Required controls:

- Capture is opt-in
- Secrets are redacted before persistence
- Raw transcript capture can be disabled
- Evidence and state can be exported
- Evidence and state can be deleted
- Project scope is recorded on every session
- Project-specific context cannot be returned to another project without an explicit policy
- Local database backups must be treated as sensitive
- Audit records must record deletion and user overrides

The user must be able to choose among these capture modes:

```text
none
metadata_only
evidence_only
full_opt_in
```

## Phase 0 acceptance criteria

Phase 0 is complete when the following are reviewable without implementation code:

### Data model

- All tables and key fields are defined
- Foreign keys, uniqueness rules, and state constraints are identified
- Append-only evidence and audit behavior are specified
- SQLite-to-PostgreSQL migration boundaries are clear

### Ontology

- Domain boundaries are explicit
- Concept ID format is defined
- Edge types are defined
- Atomic skill types are defined
- Seed-count targets are defined
- Ontology versioning is defined

### Learning policy

- Mastery levels are defined
- Evidence types are defined
- Promotion rules are defined
- Weak evidence behavior is defined
- Contradiction and forgetting behavior is defined
- User approval policy is defined

### Interoperability

- Event envelope is defined
- Context-pack schema is defined
- Adapter methods are defined
- Exactly-once or safe-retry behavior is defined
- Manual fallback behavior is defined

### Privacy

- Capture modes are defined
- Redaction requirements are defined
- Export and delete behavior are defined
- Project isolation requirements are defined

### Verification

- Phase 1 test categories are listed
- Cross-harness tests are listed
- False-mastery tests are listed
- State-history tests are listed

## Phase 1 handoff plan

After approval, Phase 1 should be executed in this order:

1. Create the repository layout
2. Add Python packaging and test configuration
3. Create migrations for the relational schema
4. Implement database constraints and state enums
5. Implement concept and ontology CRUD
6. Implement evidence and proposal CRUD
7. Implement approval and audit transactions
8. Implement FTS5 search
9. Implement the context-pack query
10. Implement the CLI
11. Add export and delete operations
12. Add contract tests
13. Stop and report evidence before any harness integration

Phase 1 must not implement automatic transcript ingestion or automatic mastery promotion until the state-transition tests are passing.

## Phase 1 acceptance-test outline

The implementation phase should include tests for:

- Concept IDs are unique and stable
- Invalid ontology edges are rejected
- Prerequisite cycles are detected
- Evidence events are immutable
- Duplicate events are idempotent
- Proposals reference existing evidence
- Upward transitions require approved evidence or a user override
- News exposure cannot create `mastered`
- Contradictory evidence reduces confidence or creates review work
- User overrides are audited
- Context retrieval respects topic and budget
- Project scope is enforced
- Export and import preserve state history
- Deletion removes the requested data and records the audit action

## Risks and mitigations

### False mastery

Mitigation: evidence-linked proposals, user approval, probes, and calibration tests.

### Overly large context packs

Mitigation: topic retrieval, token budgets, prerequisite limits, and progressive disclosure.

### Provider lock-in

Mitigation: central API, MCP, CLI, stable IDs, and harness adapters.

### Privacy leakage

Mitigation: capture modes, redaction, project scopes, local-first storage, and export/delete controls.

### Ontology drift

Mitigation: ontology versions, deprecated nodes, aliases, migration records, and reference URIs.

### Duplicate evidence

Mitigation: stable event IDs, source hashes, and idempotent ingestion.

### Model evaluator drift

Mitigation: record evaluator model and version for every proposal and rerun calibration tests after evaluator changes.

## Open decisions for review

These decisions do not block the architecture, but they should be settled before Phase 1 implementation:

1. SQLAlchemy or SQLModel
2. FastAPI-only API or FastAPI plus a separate MCP process
3. Exact local encryption approach
4. Whether raw transcript capture is enabled by default
5. Whether manual approval is required for all state changes or only upward mastery transitions
6. Initial evaluator model provider
7. Initial review-dashboard technology
8. Whether `desired_depth` is a fixed enum or a user-editable scale

## Definition of done for this plan

The plan is ready for implementation when the user approves:

- The relational schema
- The mastery and evidence policy
- The event envelope
- The context-pack contract
- The adapter contract
- The privacy defaults
- The initial ontology allocation
- The Phase 1 implementation sequence
