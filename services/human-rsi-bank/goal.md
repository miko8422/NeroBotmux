# LLM and Agent Human-RSI Knowledge Bank

## Project purpose

Build a provider-neutral learning system that helps one human keep pace with modern LLM and Agent technology.

The system maintains an auditable map of the user's understanding of LLM and Agent concepts. It learns from ordinary conversations, daily news sessions, technical discussions, quizzes, and manual corrections. It then gives each agent the relevant knowledge state so the agent can choose appropriate explanations, prerequisites, examples, and learning probes.

The authoritative knowledge state must work across Claude Code, Codex, Antigravity, API agents, and future harnesses. No harness-specific memory system may be the source of truth.

## Primary outcome

A user can discuss a concept in one harness, switch to another harness, and continue at the correct level without losing the recorded learning state.

A successful pilot should support this flow:

1. The user discusses KV cache in Codex.
2. The system records evidence about the user's understanding.
3. The curator proposes a state update.
4. The user approves or rejects the proposal.
5. The user opens Claude Code or Antigravity.
6. The new harness retrieves the same state.
7. The agent skips material the user has mastered and probes uncertain subskills.

## Scope

The initial knowledge domain is limited to:

- Large language models
- Agent architectures
- Tool use and function calling
- Retrieval and memory systems
- MCP and agent protocols
- Inference, serving, and optimization
- Quantization and model deployment
- Evaluation and benchmarking
- Safety, permissions, and sandboxing
- Multi-agent systems and orchestration

The system is single-user and local-first in the first release.

## Non-goals

- Storing a full encyclopedia of explanations in the competency database
- Replacing the user's preferred agent harness
- Training or fine-tuning a model
- Claiming that ordinary conversation changes model weights
- Supporting every academic or personal knowledge domain in the first release
- Automatically declaring mastery from agreement, repetition, or passive exposure

## Design principles

### Provider neutrality

Claude Code, Codex, Antigravity, and other harnesses are clients. The central service owns the canonical concept IDs, evidence, proposals, and current user state.

### Relational authority

Use a relational database for the authoritative state. Mastery, evidence, prerequisites, review history, and user overrides need transactions and exact queries.

### Local-first database plan

Phase 1 uses SQLite with a small standard-library `sqlite3` layer and FTS5. This keeps the local MVP dependency-light while preserving the relational migration path.

Phase 2 can migrate to PostgreSQL for multi-device synchronization, multiple users, and hosted workers. `pgvector` may be added as a secondary semantic-search index. It must not replace the relational state.

### Evidence before promotion

Every change in mastery level must reference evidence. Weak evidence creates a proposal or a review task instead of a silent update.

### Separate level and confidence

The system must distinguish the estimated level from confidence in that estimate. A user may be classified as `can_explain` with low confidence and receive a short verification probe.

### Compact context

Agents receive only the concept nodes relevant to the current topic. The entire knowledge bank must never be injected into every prompt.

### User control

The user can inspect, edit, approve, reject, export, and delete knowledge state and evidence.

## Knowledge model

### Concept ontology

Each concept has a stable ID, canonical term, aliases, domain, references, and relationships.

Supported relationships include:

- `prerequisite`
- `part_of`
- `related`
- `contrast`
- `supersedes`

### Atomic skills

Each concept is decomposed into observable abilities such as:

- Recognize the term
- Explain the core mechanism
- Apply the concept
- Compare it with a related concept
- Diagnose a failure involving it
- Transfer it to a new architecture
- Teach it accurately

The bank stores the compact rubric and references. Long explanations belong in external documentation or a separate reference corpus.

### Mastery levels

Use this initial progression:

```text
unseen -> encountered -> recognized -> can_explain -> can_apply -> can_transfer -> mastered
```

News exposure normally produces `encountered`. Mastery promotion requires explanation, application, transfer, or teaching evidence.

## Core data model

Required tables:

- `users`
- `sessions`
- `concepts`
- `concept_aliases`
- `concept_edges`
- `atomic_skills`
- `user_concept_state`
- `evidence_events`
- `state_proposals`
- `misconceptions`
- `review_queue`
- `audit_log`

Important `user_concept_state` fields include:

- `user_id`
- `concept_id`
- `level`
- `confidence`
- `desired_depth`
- `last_verified_at`
- `review_due_at`
- `user_override`
- `current_misconception_count`

Important `evidence_events` fields include:

- `session_id`
- `concept_id`
- `source_type`
- `evidence_type`
- `excerpt`
- `source_ref`
- `evaluator_model`
- `evaluator_version`
- `score`
- `created_at`

The evidence ledger is append-only. Current state is a materialized projection derived from approved evidence and user overrides.

## Update pipeline

1. An adapter starts or resumes a session.
2. The service identifies the topic and retrieves relevant concept state.
3. The adapter injects a compact context pack.
4. User, assistant, and tool events are captured when permitted.
5. A curator extracts concept candidates and evidence.
6. The curator creates state proposals.
7. The system runs a probe when evidence is weak or contradictory.
8. The user approves or rejects proposals during the initial releases.
9. Approved evidence is committed to the ledger.
10. The current user state is recomputed.
11. The next session retrieves the updated state.

A single assistant explanation does not count as evidence of user mastery. A user agreeing with an explanation does not count as mastery evidence.

## Provider and harness adapters

### Claude Code

Use MCP for database operations. Use `SessionStart` and `PreCompact` for context retrieval, and `Stop` or `SessionEnd` for evidence submission. Keep `CLAUDE.md` limited to adapter instructions and operating preferences.

### Codex

Use MCP and `AGENTS.md` for durable adapter instructions. Use lifecycle hooks or plugin hooks where available. Provide a wrapper and manual CLI fallback for environments without hooks.

### Antigravity

Use global or workspace MCP configuration, rules, skills, and JSON hooks. Add an MCP App dashboard later if an embedded review interface is valuable.

### Other harnesses

Support the same contract through an API sidecar, SDK middleware, CLI wrapper, or manual Markdown context pack.

Every adapter implements:

```text
start_session()
get_context(topic)
inject_context(context)
capture_event(event)
flush_session()
health_check()
```

## Service interfaces

Expose the same capabilities through REST or JSON, MCP, and a CLI.

Required operations:

```text
start_session
get_context
search_concepts
record_evidence
propose_update
run_probe
list_review_queue
approve_update
reject_update
create_learning_plan
export_bank
import_bank
```

## Context pack

A context pack should be small and structured.

```json
{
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
  "response_policy": "Skip basic definitions and probe serving tradeoffs"
}
```

## Project phases

### Phase 0 — Specification and seed ontology

Deliverables:

- `goal.md`
- Project graph
- Database schema draft
- Evidence and update policy
- Privacy policy
- Initial ontology of roughly 100–300 concepts
- Adapter contract

Completion condition: the schema and update rules can be reviewed without implementation code.

### Phase 1 — Local competency bank

Build:

- SQLite migrations
- Relational tables
- FTS5 search
- Append-only evidence ledger
- Materialized current-state projection
- REST or JSON service
- CLI
- Basic review dashboard
- Export and delete functions

Completion condition: concepts, evidence, proposals, approvals, and state history work without any agent integration.

### Phase 2 — Curator and proposal engine

Build:

- Transcript ingestion
- Concept extraction
- Evidence classification
- Proposal generation
- Confidence estimation
- Misconception tracking
- Short verification probes

Completion condition: the system produces reviewable proposals and never silently promotes mastery.

### Phase 3 — Adaptive learning runtime

Build:

- Topic-aware context retrieval
- Explanation-depth policy
- Prerequisite detection
- Learning plans
- Review scheduling
- “What should I learn next?” queries

Completion condition: the same question produces different depth and probing behavior according to the approved user state.

### Phase 4 — Harness adapters

Implement in this order:

1. Manual CLI and Markdown context pack
2. Codex adapter
3. Claude Code adapter
4. Antigravity adapter
5. API middleware for other agents

Completion condition: switching harnesses preserves the same user state and produces exactly-once evidence capture.

### Phase 5 — Synchronization and scale

Add only after the local system is stable:

- PostgreSQL
- Optional pgvector index
- Background workers
- Multi-device synchronization
- Authentication
- Encryption and redaction
- Conflict resolution

## Success criteria

- A concept can be represented without storing a long explanation.
- Every mastery change has inspectable evidence.
- News exposure does not falsely create mastery.
- The user can correct any state.
- Context retrieval is topic-relevant and compact.
- Switching between Codex, Claude Code, and Antigravity preserves state.
- Events are captured exactly once or safely retried.
- Project-specific information cannot leak into another project.
- The system can be exported and restored without provider lock-in.

## Initial repository layout

```text
human-rsi-bank/
├── goal.md
├── PROJECT_GRAPH.md
├── README.md
├── pyproject.toml
├── migrations/
├── ontology/
│   ├── concepts.yaml
│   ├── edges.yaml
│   └── skill_rubrics.yaml
├── service/
│   ├── api/
│   ├── db/
│   ├── curator/
│   ├── retrieval/
│   └── policies/
├── adapters/
│   ├── cli/
│   ├── codex/
│   ├── claude_code/
│   └── antigravity/
├── dashboard/
├── tests/
└── data/
    ├── exports/
    └── raw_transcripts/
```

## Codex starting instruction

Read `goal.md` and `PROJECT_GRAPH.md` before making implementation changes. First produce a read-only technical plan for Phase 0. Do not implement the database, adapters, or dashboard until the schema, event envelope, update policy, and acceptance tests have been reviewed.
