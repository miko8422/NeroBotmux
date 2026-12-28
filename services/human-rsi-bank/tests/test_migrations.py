from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from service.db.migrate import apply_migrations


class MigrationTests(unittest.TestCase):
    def test_initial_migration_is_applied_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bank.sqlite3"
            self.assertEqual(apply_migrations(path), [1])
            self.assertEqual(apply_migrations(path), [])
            connection = sqlite3.connect(path)
            try:
                self.assertIsNotNone(connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='concepts'").fetchone())
                self.assertEqual(connection.execute("SELECT version FROM schema_migrations").fetchall(), [(1,)])
            finally:
                connection.close()
