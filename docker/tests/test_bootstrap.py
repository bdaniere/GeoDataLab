import fcntl
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "docker" / "postgres" / "bootstrap.sh"


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name)
        self.backups = directory / "backups"
        self.backups.mkdir()
        self.calls = directory / "calls"
        docker = directory / "docker"
        docker.write_text(
            """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
payload = ""
if "pg_restore" in args or any("pg_restore --single-transaction" in a for a in args):
    payload = sys.stdin.read()
with open(os.environ["CALLS"], "a", encoding="utf-8") as calls:
    calls.write(json.dumps({"args": args, "payload": payload}) + "\\n")
if "psql" in " ".join(args):
    print(os.environ.get("OBJECTS", "0"))
elif "pg_restore" in args:
    sys.exit(int(os.environ.get("ARCHIVE_STATUS", "0")))
elif any("pg_restore --single-transaction" in a for a in args):
    sys.exit(int(os.environ.get("RESTORE_STATUS", "0")))
elif "list" in args and "dags" in args:
    print("full_pipeline  /opt/airflow/dags/full_pipeline.py")
elif "state" in args and "dags" in args:
    print(os.environ.get("DAG_STATE", "success"))
""",
            encoding="utf-8",
        )
        docker.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update(
            {
                "PATH": f"{directory}{os.pathsep}{os.defpath}",
                "CALLS": str(self.calls),
                "BOOTSTRAP_BACKUP_DIR": str(self.backups),
                "GEODATALAB_BACKUP_DIR": str(self.backups),
                "GEODATALAB_ROOT": str(ROOT),
                "GEODATALAB_DB_ENV_FILE": str(directory / ".env"),
                "COMPOSE_PROJECT_NAME": "bootstrap_test",
            }
        )
        for key in ("OBJECTS", "ARCHIVE_STATUS", "RESTORE_STATUS", "DAG_STATE"):
            self.env.pop(key, None)

    def run_bootstrap(self):
        return subprocess.run(
            ["sh", str(SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def recorded_calls(self):
        if not self.calls.exists():
            return []
        return [
            json.loads(line)
            for line in self.calls.read_text(encoding="utf-8").splitlines()
        ]

    def test_existing_database_is_left_untouched(self):
        self.env["OBJECTS"] = "4"
        (self.backups / "geodatalab_old.dump").write_text("archive")
        result = self.run_bootstrap()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.recorded_calls()), 1)
        self.assertIn("aucune restauration", result.stdout)

    def test_empty_database_restores_most_recent_archive(self):
        old = self.backups / "geodatalab_old.dump"
        new = self.backups / "geodatalab_new.dump"
        old.write_text("old")
        new.write_text("new")
        os.utime(old, (1, 1))
        os.utime(new, (2, 2))
        result = self.run_bootstrap()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.recorded_calls()
        self.assertEqual(calls[1]["payload"], "new")
        self.assertTrue(any("pg_restore --single-transaction" in " ".join(c["args"]) for c in calls))
        self.assertFalse((self.backups / ".bootstrap_bootstrap_test.state").exists())

    def test_empty_database_without_archive_runs_full_pipeline(self):
        result = self.run_bootstrap()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [call["args"] for call in self.recorded_calls()]
        self.assertTrue(any("build" in args and "ingestion" in args and "dbt" in args and "geoserver-publish" in args for args in calls))
        self.assertTrue(any("trigger" in args and "full_pipeline" in args for args in calls))
        self.assertFalse((self.backups / ".bootstrap_bootstrap_test.state").exists())

    def test_failed_pipeline_blocks_automatic_restart(self):
        self.env["DAG_STATE"] = "failed"
        result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.backups / ".bootstrap_bootstrap_test.state").exists())
        before = self.recorded_calls()
        result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.recorded_calls(), before)

    def test_invalid_archive_does_not_fall_back_to_ingestion(self):
        (self.backups / "geodatalab_bad.dump").write_text("bad")
        self.env["ARCHIVE_STATUS"] = "1"
        result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.backups / ".bootstrap_bootstrap_test.state").exists())
        self.assertFalse(any("build" in call["args"] for call in self.recorded_calls()))

    def test_failed_restore_preserves_marker(self):
        (self.backups / "geodatalab_valid.dump").write_text("archive")
        self.env["RESTORE_STATUS"] = "1"
        result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((self.backups / ".bootstrap_bootstrap_test.state").exists())
        self.assertFalse(any("build" in call["args"] for call in self.recorded_calls()))

    def test_concurrent_bootstrap_is_rejected(self):
        lock_path = self.backups / ".bootstrap_bootstrap_test.lock"
        with lock_path.open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("déjà en cours", result.stderr)
        self.assertEqual(self.recorded_calls(), [])

    def test_unexpected_database_response_stops_initialization(self):
        self.env["OBJECTS"] = "unknown"
        result = self.run_bootstrap()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Impossible de déterminer", result.stderr)
        self.assertFalse((self.backups / ".bootstrap_bootstrap_test.state").exists())


if __name__ == "__main__":
    unittest.main()
