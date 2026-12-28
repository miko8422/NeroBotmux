# Human-RSI context adapter for Codex

When the task involves LLM or Agent learning, use the `human-rsi-bank` MCP server if it is configured.

Before explaining a topic, retrieve the relevant context with `get_context` or `learning_plan`. Respect the returned level, confidence, misconceptions, prerequisites, and response policy.

Record user evidence only when the event contains the user's own words or an explicit manual classification. Do not treat assistant output, tool output, or passive agreement as mastery evidence.

Create a proposal for upward state changes. Do not claim that the state changed until the user approves the proposal.
