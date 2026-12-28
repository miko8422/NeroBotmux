"""Apply checked-in SQL migrations to a SQLite database."""
from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def apply_migrations(db_path: str | Path, migrations_dir: str | Path = DEFAULT_MIGRATIONS_DIR) -> list[int]:
    path = Path(db_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        applied: list[int] = []
        for migration in sorted(Path(migrations_dir).glob("*.sql")):
            match = re.match(r"(\d+)_", migration.name)
            if not match:
                continue
            version = int(match.group(1))
            exists = connection.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone()
            if exists:
                continue
            connection.executescript(migration.read_text(encoding="utf-8"))
            connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
            connection.commit()
            applied.append(version)
        return applied
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply human-RSI SQLite migrations")
    parser.add_argument("--db", required=True)
    parser.add_argument("--migrations-dir", default=str(DEFAULT_MIGRATIONS_DIR))
    args = parser.parse_args()
    applied = apply_migrations(args.db, args.migrations_dir)
    print({"applied": applied, "database": args.db})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
