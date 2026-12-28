"""Load the versioned LLM/Agent seed ontology into a knowledge-bank database."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

# Allow direct execution from the repository root without an editable install.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from service.core import KnowledgeBankService
from service.db import Database

def seed(db_path: str, ontology_path: str) -> dict[str, int | str]:
    payload = json.loads(Path(ontology_path).read_text(encoding='utf-8'))
    db = Database(db_path)
    service = KnowledgeBankService(db)
    try:
        concepts = payload.get('concepts', [])
        edges = payload.get('edges', [])
        skills = payload.get('skills', [])
        for item in concepts:
            service.upsert_concept(item['concept_id'], item['canonical_term'], item['domain'], item.get('scope_statement'), item.get('reference_uri'), item.get('aliases', []), item.get('ontology_version', payload.get('ontology_version', '1')))
        for item in edges:
            service.add_edge(item['from_concept_id'], item['to_concept_id'], item['edge_type'], float(item.get('weight', 1.0)), item.get('source'))
        for item in skills:
            service.add_skill(item['concept_id'], item['skill_type'], item['rubric'], item.get('reference_uri'), item.get('version', '1'))
        return {'ontology_version': str(payload.get('ontology_version', '1')), 'concepts': len(concepts), 'edges': len(edges), 'skills': len(skills), 'database': str(db.path)}
    finally:
        db.close()

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', default='./data/bank.sqlite3')
    parser.add_argument('--ontology', default='ontology/concepts.json')
    args = parser.parse_args()
    print(json.dumps(seed(args.db, args.ontology), indent=2, sort_keys=True))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
