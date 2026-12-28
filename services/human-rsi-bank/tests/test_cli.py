from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliContractTests(unittest.TestCase):
    def test_cli_init_and_add_user(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "bank.sqlite3"
            base = [sys.executable, "-m", "adapters.cli.main", "--db", str(db)]
            init = subprocess.run(base + ["init"], capture_output=True, text=True, check=False)
            self.assertEqual(init.returncode, 0, init.stderr)
            self.assertEqual(json.loads(init.stdout)["status"], "ok")
            add = subprocess.run(base + ["add-user", "CLI User", "--user-id", "cli-user"], capture_output=True, text=True, check=False)
            self.assertEqual(add.returncode, 0, add.stderr)
            self.assertEqual(json.loads(add.stdout)["id"], "cli-user")

    def test_cli_curate_jsonl_creates_reviewable_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "bank.sqlite3"
            transcript = root / "transcript.jsonl"
            transcript.write_text(
                '{"event_id":"line-1","source_type":"chat","event_type":"user_question","text":"What is KV cache?"}\n'
                '{"event_id":"line-2","role":"assistant","content":"KV cache stores attention keys and values."}\n',
                encoding="utf-8",
            )
            base = [sys.executable, "-m", "adapters.cli.main", "--db", str(db)]
            commands = [
                base + ["init"],
                base + ["add-user", "CLI User", "--user-id", "cli-user"],
                base + ["add-concept", "llm.attention.kv_cache", "KV cache", "llm"],
            ]
            for command in commands:
                result = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
            curated = subprocess.run(base + ["curate", "cli-user", "--input", str(transcript)], capture_output=True, text=True, check=False)
            self.assertEqual(curated.returncode, 0, curated.stderr)
            payload = json.loads(curated.stdout)
            self.assertEqual(len(payload), 2)
            self.assertEqual(len(payload[0]["proposals"]), 1)
            self.assertEqual(payload[1]["candidates"], [])

            dry_run = subprocess.run(base + ["curate", "cli-user", "--input", str(transcript), "--dry-run"], capture_output=True, text=True, check=False)
            self.assertEqual(dry_run.returncode, 0, dry_run.stderr)
            self.assertTrue(dry_run.stdout)
