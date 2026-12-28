# Seed ontology

`concepts.json` is a versioned starter vocabulary limited to LLM and Agent engineering. It stores canonical terms, aliases, scope statements, prerequisite edges, and a small set of atomic skill rubrics. It is intentionally a seed catalog rather than a full encyclopedia.

Load it into a local database with:

```bash
python3 scripts/seed_ontology.py --db ./data/bank.sqlite3
```

The loader is idempotent for concepts, aliases, edges, and skill versions. Extend the JSON and increment `ontology_version` when changing the shared vocabulary.
