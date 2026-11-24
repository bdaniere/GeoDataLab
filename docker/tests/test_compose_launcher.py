import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "compose.sh"


class ComposeLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "project with spaces"
        (self.root / "docker").mkdir(parents=True)
        shutil.copy(SCRIPT, self.root / "docker" / "compose.sh")
        self.bin = Path(self.temporary.name) / "bin"
        self.bin.mkdir()
        self.command("id", 'printf "1234\\n"')
        self.command("stat", 'printf "5678\\n"')
        self.command(
            "docker",
            'printf "%s\\n" "$GEODATALAB_ROOT" "$GEODATALAB_DB_ENV_FILE" '
            '"$GEODATALAB_BACKUP_DIR" "$GEODATALAB_HOST_UID" "$DOCKER_GID" "$@"',
        )
        self.env = os.environ.copy()
        for name in ("GEODATALAB_DB_ENV_FILE", "GEODATALAB_BACKUP_DIR"):
            self.env.pop(name, None)
        self.env["PATH"] = f"{self.bin}{os.pathsep}{os.defpath}"

    def command(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_launcher(self, *args):
        return subprocess.run(
            ["sh", str(self.root / "docker" / "compose.sh"), *args],
            cwd=self.temporary.name,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_derives_paths_and_forwards_compose_arguments(self):
        result = self.run_launcher("--profile", "airflow", "ps", "-a")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                str(self.root),
                str(self.root / "docker" / ".env"),
                str(self.root / "backups"),
                "1234",
                "5678",
                "compose",
                "--env-file",
                str(self.root / "docker" / ".env"),
                "-f",
                str(self.root / "docker" / "docker-compose.yml"),
                "--profile",
                "airflow",
                "ps",
                "-a",
            ],
        )
        self.assertEqual((self.root / "backups").stat().st_mode & 0o777, 0o700)

    def test_socket_error_stops_before_running_compose(self):
        self.command("stat", 'echo "socket unavailable" >&2; exit 1')
        result = self.run_launcher("ps")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("socket unavailable", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse((self.root / "backups").exists())

    def test_existing_backup_directory_permissions_are_preserved(self):
        directory = self.root / "backups"
        directory.mkdir(mode=0o750)
        directory.chmod(0o750)
        result = self.run_launcher("ps")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(directory.stat().st_mode & 0o777, 0o750)

    def test_explicit_config_and_backup_paths_are_preserved(self):
        config = Path(self.temporary.name) / "custom.env"
        backup = Path(self.temporary.name) / "custom backups"
        self.env["GEODATALAB_DB_ENV_FILE"] = str(config)
        self.env["GEODATALAB_BACKUP_DIR"] = str(backup)
        result = self.run_launcher("ps")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[1:3], [str(config), str(backup)])
        self.assertTrue(backup.is_dir())
        self.assertFalse((self.root / "backups").exists())


if __name__ == "__main__":
    unittest.main()
