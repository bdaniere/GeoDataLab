import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from geodatalab_ingestion.loaders.geographic.ogr_loader import OgrLoader


class DatabasePortTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.env_file = Path(self.temporary.name) / ".env"

    def test_local_port_is_read_from_env_file(self):
        self.env_file.write_text(
            "POSTGRES_USER=test\nPOSTGRES_PASSWORD=test\nPOSTGRES_DB=test\n"
            "POSTGRES_PORT=5423\n",
            encoding="utf-8",
        )
        with patch.dict(
            os.environ, {"GEODATALAB_ENV_FILE": str(self.env_file)}, clear=True
        ):
            self.assertEqual(OgrLoader()._get_database_environment()["PGPORT"], "5423")

    def test_container_environment_overrides_host_port(self):
        self.env_file.write_text(
            "POSTGRES_USER=test\nPOSTGRES_PASSWORD=test\nPOSTGRES_DB=test\nPOSTGRES_PORT=5423\n",
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {"GEODATALAB_ENV_FILE": str(self.env_file), "POSTGRES_PORT": "5432"},
            clear=True,
        ):
            self.assertEqual(OgrLoader()._get_database_environment()["PGPORT"], "5432")

    def test_default_port_is_5432(self):
        with patch.dict(
            os.environ,
            {
                "POSTGRES_USER": "test",
                "POSTGRES_PASSWORD": "test",
                "POSTGRES_DB": "test",
            },
            clear=True,
        ):
            self.assertEqual(OgrLoader()._get_database_environment()["PGPORT"], "5432")

    def test_empty_port_is_rejected(self):
        with (
            patch.dict(os.environ, {"POSTGRES_PORT": ""}, clear=True),
            self.assertRaisesRegex(ValueError, "POSTGRES_PORT"),
        ):
            OgrLoader()._get_database_environment()

    def test_missing_env_file_is_reported(self):
        with (
            patch.dict(
                os.environ, {"GEODATALAB_ENV_FILE": str(self.env_file)}, clear=True
            ),
            self.assertRaises(FileNotFoundError),
        ):
            OgrLoader()._get_database_environment()


if __name__ == "__main__":
    unittest.main()
