# MCP adapter

The server exposes the provider-neutral knowledge-bank contract over stdio. It reads `HRSI_DB_PATH` and `HRSI_USER_ID` from the environment.

Initialize the database and user first.

```bash
python3 scripts/seed_ontology.py --db ./data/bank.sqlite3
python3 -m adapters.cli.main --db ./data/bank.sqlite3 add-user "My User" --user-id local-user
```

Install the optional MCP dependency and run the server.

```bash
pip install -e '.[mcp]'
HRSI_DB_PATH=./data/bank.sqlite3 HRSI_USER_ID=local-user \
  python3 -m adapters.mcp.server
```

Tools include `get_context`, `search_concepts`, `learning_plan`, `record_evidence`, `curate_event`, `curate_transcript`, `propose_update`, `approve_update`, `list_reviews`, and `dashboard_summary`.

The server is deliberately conservative. It records evidence and creates proposals. It does not approve mastery automatically. Configure the MCP process in a harness according to that harness's local MCP settings.
