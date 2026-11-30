import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

COMPOSE_FILE = Path(__file__).resolve().parents[1] / "docker-compose.yml"


@unittest.skipUnless(shutil.which("docker"), "Docker Compose is required")
class PostgisPortTests(unittest.TestCase):
    def compose_config(self, ports):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(COMPOSE_FILE, root / "docker-compose.yml")
            values = {
                "POSTGRES_USER": "test",
                "POSTGRES_PASSWORD": "test",
                "POSTGRES_DB": "test",
                **ports,
            }
            env_file = root / ".env"
            env_file.write_text(
                "".join(f"{key}={value}\n" for key, value in values.items()),
                encoding="utf-8",
            )
            environment = os.environ.copy()
            for key in (*values, "POSTGRES_PORT"):
                environment.pop(key, None)
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "--env-file",
                    str(env_file),
                    "-f",
                    str(root / "docker-compose.yml"),
                    "--profile",
                    "tools",
                    "config",
                    "--format",
                    "json",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=True,
            )
            return json.loads(result.stdout)

    def test_postgres_port_is_used_as_host_port(self):
        config = self.compose_config({"POSTGRES_PORT": "5423"})
        self.assertEqual(config["services"]["postgis"]["ports"][0]["published"], "5423")

    def test_ingestion_uses_container_port(self):
        config = self.compose_config({"POSTGRES_PORT": "5423"})
        self.assertEqual(config["services"]["postgis"]["ports"][0]["published"], "5423")
        self.assertEqual(
            config["services"]["ingestion"]["environment"]["POSTGRES_PORT"], "5432"
        )

    def test_default_port_is_unchanged(self):
        config = self.compose_config({})
        self.assertEqual(config["services"]["postgis"]["ports"][0]["published"], "5432")


if __name__ == "__main__":
    unittest.main()
