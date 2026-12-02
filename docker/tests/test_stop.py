import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "stop.sh"


class StopTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name)
        self.backups = directory / "custom backups"
        self.calls = directory / "calls"
        self.command(directory, "id", 'printf "1234\\n"')
        self.command(directory, "stat", 'printf "5678\\n"')
        self.command(
            directory,
            "docker",
            'printf "%s\\n" "$*" >> "$CALLS"\n'
            'case "$*" in\n'
            '  *"pg_dump "*) printf archive; exit "${DUMP_STATUS:-0}" ;;\n'
            '  *"pg_restore --list"*) cat > /dev/null; exit "${LIST_STATUS:-0}" ;;\n'
            '  *"--profile tools stop") exit "${STOP_STATUS:-0}" ;;\n'
            '  *) echo "Unexpected command: $*" >&2; exit 99 ;;\n'
            "esac",
        )
        self.env = os.environ.copy()
        self.env.update(
            PATH=f"{directory}{os.pathsep}{os.defpath}",
            CALLS=str(self.calls),
            GEODATALAB_BACKUP_DIR=str(self.backups),
        )
        for name in ("DUMP_STATUS", "LIST_STATUS", "STOP_STATUS"):
            self.env.pop(name, None)

    def command(self, directory, name, body):
        path = directory / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_stop(self, *args):
        return subprocess.run(
            ["sh", str(SCRIPT), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_backup_is_validated_before_project_stop_without_volume_removal(self):
        result = self.run_stop()
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 3)
        self.assertIn("pg_dump ", calls[0])
        self.assertIn("pg_restore --list", calls[1])
        self.assertTrue(calls[2].endswith("--profile tools stop"))
        archives = list(self.backups.iterdir())
        self.assertEqual(len(archives), 1)
        self.assertEqual(archives[0].suffix, ".dump")
        self.assertEqual(archives[0].read_bytes(), b"archive")

    def test_dump_failure_prevents_stop_and_removes_partial_backup(self):
        self.env["DUMP_STATUS"] = "1"
        self.assert_backup_failure(expected_calls=1)

    def test_archive_validation_failure_prevents_stop(self):
        self.env["LIST_STATUS"] = "1"
        self.assert_backup_failure(expected_calls=2)

    def assert_backup_failure(self, expected_calls):
        result = self.run_stop()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GeoDataLab ne sera pas arrete", result.stderr)
        calls = self.calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), expected_calls)
        self.assertFalse(any("--profile tools stop" in call for call in calls))
        self.assertEqual(list(self.backups.iterdir()), [])

    def test_stop_failure_is_propagated_and_backup_is_kept(self):
        self.env["STOP_STATUS"] = "7"
        result = self.run_stop()
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(len(list(self.backups.glob("*.dump"))), 1)

    def test_arguments_are_rejected_before_backup_or_stop(self):
        result = self.run_stop("--volumes")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Usage:", result.stderr)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
