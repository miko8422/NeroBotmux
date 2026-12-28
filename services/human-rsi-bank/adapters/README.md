# Harness adapters

The knowledge bank is provider-neutral. Every adapter retrieves context from the same service and sends user-grounded evidence back through the same contract.

- `cli/` provides local commands, transcript curation, and context packs.
- `mcp/` provides an optional stdio MCP server.
- `codex/` contains Codex instruction guidance.
- `claude_code/` contains Claude Code instruction guidance.
- `antigravity/` contains Antigravity integration guidance.

The current repository does not install lifecycle hooks into an external harness. Each harness configuration should point to the local MCP server, HTTP sidecar, or CLI wrapper and keep proposal approval visible.
