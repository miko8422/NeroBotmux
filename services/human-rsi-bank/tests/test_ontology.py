from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.seed_ontology import seed
from service.db import Database


class OntologySeedTests(unittest.TestCase):
    def test_seed_is_idempotent_and_keeps_llm_agent_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bank.sqlite3"
            ontology_path = Path("ontology/concepts.json")
            first = seed(str(db_path), str(ontology_path))
            second = seed(str(db_path), str(ontology_path))
            self.assertEqual(first["concepts"], 130)
            self.assertEqual(first["edges"], 27)
            self.assertEqual(first["skills"], 154)
            self.assertEqual(first, second)
            db = Database(str(db_path))
            try:
                domains = {row[0] for row in db.connection.execute("SELECT DISTINCT domain FROM concepts")}
                self.assertEqual(domains, {"llm", "agent", "deployment"})
                self.assertEqual(db.connection.execute("SELECT COUNT(*) FROM concepts").fetchone()[0], 130)
                self.assertGreater(db.connection.execute("SELECT COUNT(*) FROM atomic_skills").fetchone()[0], 0)
            finally:
                db.close()
