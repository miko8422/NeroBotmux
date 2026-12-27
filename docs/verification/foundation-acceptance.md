# Foundation acceptance

## Passed

- `npm run foundation:typecheck`
- `npm run foundation:test`
- 5 foundation tests passed
- repository visibility verified as `PUBLIC`

The foundation tests cover event/time-step wake, non-destructive observation,
idempotent control queue, epoch handoff, scheduled-job boundary, Lark event
normalization, durable Manager session reopening and archive lookup.

## Legacy suite status

The repository-wide `npm test` command was started for regression visibility.
It reached legacy suites that require host capabilities unavailable in this
workspace, including tmux IPC, daemon/MCP services, configured bot credentials,
native CLI processes and long-running integration timing. The observed failures
were in pre-existing botmux tests such as SQLite recovery, dashboard IPC,
Codex RPC, worker integration and terminal picker tests. No failure originated
from `test/foundation-runtime.test.ts`.

The full legacy command was stopped after the environment-dependent failures
became repetitive. It remains available for a local machine with the original
botmux services configured.

## Re-run cell

```bash
# From the NeroBotmux checkout
npm run foundation:typecheck
npm run foundation:test

# Optional legacy regression suite on a configured botmux host
npm test
```

