# Human-RSI Knowledge Bank Project Graph

The repository keeps the central competency state independent from the model provider or agent harness. Harnesses send normalized events and request compact context packs through the same contract.

```mermaid
flowchart TD
    U["User"] --> H["Codex / Claude Code / Antigravity / other harness"]
    H --> A["CLI, MCP, HTTP, or wrapper adapter"]
    A --> S["Knowledge-bank service"]
    S --> C["Context and learning plan"]
    S --> I["Evidence and transcript ingestion"]
    S --> P["Curator and proposals"]
    S --> R["Review and approval"]
    C --> D["SQLite authority"]
    I --> D
    P --> D
    R --> D
```

## Learning update flow

```mermaid
flowchart TD
    A["Adapter receives event"] --> N["Normalize role and provenance"]
    N --> X["Extract concept evidence"]
    X --> L["Append evidence"]
    L --> Q["Create proposal or misconception review"]
    Q --> H["Human reviews proposal or probe"]
    H --> U["Approved competency state"]
    U --> C["Next context pack and learning plan"]
```

The core stores extracted evidence metadata. It does not persist raw transcripts by default. An adapter can retain a provider-specific reference when its capture policy explicitly permits it.

## Authority boundaries

```mermaid
flowchart LR
    M["Native harness memory"] --> P["Operational preferences"]
    E["Normalized user-grounded event"] --> L["Evidence ledger"]
    L --> S["Reviewable proposal"]
    S --> K["Approved competency state"]
    K --> X["Provider-neutral context"]
    X --> M
```

Native harness memory may cache operational preferences. The approved competency state in the bank is authoritative for LLM and Agent learning depth.

## Database relationship graph

```mermaid
flowchart TD
    C["concepts"] --> E["concept_edges"]
    C --> K["atomic_skills"]
    C --> S["user_concept_state"]
    U["users"] --> T["sessions"]
    T --> V["evidence_events"]
    V --> P["state_proposals"]
    P --> A["audit_log"]
    P --> S
    V --> M["misconceptions"]
    M --> Q["review_queue"]
```

## Current adapter choices

| Harness | Current path | Authority behavior |
|---|---|---|
| Codex | MCP when configured, otherwise CLI or HTTP context pack | Proposal approval stays in the bank |
| Claude Code | MCP when configured, otherwise wrapper or manual context pack | Assistant output is never user evidence by default |
| Antigravity | MCP configuration or HTTP sidecar | Provider name is preserved as event metadata |
| Other harnesses | Normalized event contract | Unknown source names are mapped to the ledger's stable source types |

## Implementation phases

| Phase | Status | Repository result |
|---|---|---|
| 0 | Complete | Goal, graph, and read-only technical plan |
| 1 | Complete | SQLite schema, migration, service, API, CLI, contracts |
| 2 | Complete baseline | Deterministic curator, transcript normalizer, misconceptions, probes, proposals |
| 3 | Complete baseline | Adaptive context, learning plans, review queue, dashboard summary |
| 4 | Portable baseline | MCP server and harness guidance files |
| 5 | Extension point | PostgreSQL, `pgvector`, hosted workers, auth, sync, and model-backed extraction |
```
