import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run_ingestion


class IngestionConfigurationTests(unittest.TestCase):
    def run_with_arguments(self, arguments):
        with (
            patch.object(sys, "argv", ["run_ingestion.py", *arguments]),
            patch.object(
                run_ingestion, "load_configuration", wraps=run_ingestion.load_configuration
            ) as load,
            patch.object(run_ingestion, "build_source"),
            patch.object(run_ingestion, "build_destination"),
            patch.object(run_ingestion, "IngestionRunner") as runner,
            patch.object(run_ingestion.IngestionReport, "format_result", return_value="OK"),
            patch("builtins.print"),
        ):
            runner.return_value.run.return_value.success = True
            self.assertEqual(run_ingestion.main(), 0)
            return load.call_args.args[0]

    def test_default_configuration_exists(self):
        path = self.run_with_arguments([])
        self.assertEqual(path.name, "consommation_froid_chaud_iris_2025.json")

    def test_explicit_configuration_is_used(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "custom.json"
            path.write_text('{"source": {}, "destination": {}}', encoding="utf-8")
            self.assertEqual(self.run_with_arguments(["--config", str(path)]), path)

    def test_configuration_digest_prevents_import_after_edit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('{"source": {}, "destination": {}}', encoding="utf-8")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(run_ingestion.load_configuration(path, digest)["source"], {})
            path.write_text('{"source": {"name": "changed"}, "destination": {}}', encoding="utf-8")
            with (
                patch.object(sys, "argv", ["run_ingestion.py", "--config", str(path), "--config-sha256", digest]),
                patch.object(run_ingestion, "build_source") as build_source,
                patch("sys.stderr"),
            ):
                self.assertEqual(run_ingestion.main(), 1)
                build_source.assert_not_called()


if __name__ == "__main__":
    unittest.main()
