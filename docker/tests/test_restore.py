import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "postgres" / "restore.sh"


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name)
        self.archive = directory / "backup.dump"
        self.archive.write_bytes(b"archive")
        self.calls = directory / "calls"
        docker = directory / "docker"
        docker.write_text(
            "#!/bin/sh\n"
            'printf "<CALL>%s\\n" "$*" >> "$CALLS"\n'
            'case "$*" in\n'
            '  *"pg_restore --list"*) exit "${LIST_STATUS:-0}" ;;\n'
            '  *"--single-transaction"*) exit "${RESTORE_STATUS:-0}" ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        docker.chmod(0o755)
        self.env = os.environ.copy()
        self.env["PATH"] = f"{directory}{os.pathsep}{os.defpath}"
        self.env["CALLS"] = str(self.calls)

    def run_restore(self):
        return subprocess.run(
            ["sh", str(SCRIPT), str(self.archive), "--main"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_main_restore_validates_archive_and_restores_transactionally(self):
        result = self.run_restore()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text(encoding="utf-8").split("<CALL>")[1:]
        self.assertEqual(len(calls), 2)
        self.assertIn("pg_restore --list", calls[0])
        self.assertIn("--single-transaction", calls[1])
        self.assertIn("--clean --if-exists", calls[1])
        self.assertIn('"$POSTGRES_DB"', calls[1])
        self.assertNotIn("createdb", calls[1])

    def test_invalid_archive_is_not_restored(self):
        self.env["LIST_STATUS"] = "1"
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        calls = self.calls.read_text(encoding="utf-8").split("<CALL>")[1:]
        self.assertEqual(len(calls), 1)

    def test_main_restore_failure_is_reported(self):
        self.env["RESTORE_STATUS"] = "1"
        result = self.run_restore()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Restauration échouée", result.stderr)


if __name__ == "__main__":
    unittest.main()
