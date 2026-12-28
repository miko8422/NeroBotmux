# Human-RSI context adapter

Use the `human-rsi-bank` MCP server for LLM and Agent learning context when it is available.

Retrieve topic context before teaching. Use the user's current level and confidence to select explanation depth. Ask a probe when the context marks a concept as uncertain.

Only record evidence grounded in the user's own response or an explicit manual review. Assistant explanations are not user evidence. Upward mastery changes must remain reviewable proposals.
