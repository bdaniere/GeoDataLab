import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish


class LayerConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.layer = publish.load_layers(publish.ROOT / "layers")[0]

    def write_layer(self, filename, layer):
        (self.directory / filename).write_text(json.dumps(layer), encoding="utf-8")

    def test_loads_each_file_in_filename_order(self):
        self.write_layer("b.json", {**self.layer, "name": "second"})
        self.write_layer("a.json", {**self.layer, "name": "first"})
        self.assertEqual(
            [layer["name"] for layer in publish.load_layers(self.directory)],
            ["first", "second"],
        )

    def test_empty_invalid_or_duplicate_catalogue_fails(self):
        with self.assertRaisesRegex(ValueError, "No layer configuration"):
            publish.load_layers(self.directory)

        invalid = self.directory / "invalid.json"
        invalid.write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid JSON.*invalid.json"):
            publish.load_layers(self.directory)
        self.write_layer("invalid.json", {"name": "incomplete"})
        with self.assertRaisesRegex(ValueError, "Missing fields.*invalid.json"):
            publish.load_layers(self.directory)
        self.write_layer("invalid.json", {**self.layer, "fill": None})
        with self.assertRaisesRegex(ValueError, "Invalid layer configuration.*invalid.json"):
            publish.load_layers(self.directory)
        self.write_layer("invalid.json", self.layer)
        self.write_layer("duplicate.json", self.layer)
        with self.assertRaisesRegex(ValueError, "Duplicate layer name"):
            publish.load_layers(self.directory)

    def test_invalid_catalogue_stops_before_contacting_geoserver(self):
        (self.directory / "layers").mkdir()
        with (
            patch.object(publish, "ROOT", self.directory),
            patch.object(publish, "load_configuration"),
            patch.object(publish, "GeoServer") as server,
            self.assertLogs(level="ERROR"),
        ):
            self.assertEqual(publish.main(), 1)
        server.assert_not_called()

    def test_missing_invalid_or_external_style_stops_before_publication(self):
        styles = self.directory / "styles"
        styles.mkdir()
        for filename, content in [
            ("missing.sld", None),
            ("invalid.sld", b"<"),
            ("wrong-root.sld", b"<other/>"),
            ("../outside.sld", b"<other/>"),
        ]:
            with self.subTest(filename=filename):
                if content is not None:
                    (styles / filename).write_bytes(content)
                with patch.object(publish, "ROOT", self.directory):
                    server = Mock(spec=publish.GeoServer)
                    with self.assertRaises((OSError, ValueError)):
                        publish.publish(server, [{**self.layer, "style": filename}])
                    server.request.assert_not_called()
                    server.exists.assert_not_called()


class PublicationConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "private.env"
        environment = patch.dict(
            os.environ,
            {
                "GEODATALAB_ENV_FILE": str(self.path),
                "GEOSERVER_URL": "http://geoserver:8080/geoserver",
                "POSTGRES_HOST": "postgis",
                "POSTGRES_PORT": "5432",
            },
            clear=True,
        )
        environment.start()
        self.addCleanup(environment.stop)

    def test_mounted_secrets_override_stale_environment_but_not_network_settings(self):
        self.path.write_text(
            "POSTGRES_USER=test\nPOSTGRES_PASSWORD='test password'\nPOSTGRES_DB=test\n"
            "GEOSERVER_ADMIN_USER=test\nGEOSERVER_ADMIN_PASSWORD='test # password'\n"
            "POSTGRES_PORT=5423\nPOSTGRES_HOST=localhost\n",
            encoding="utf-8",
        )
        os.environ["GEOSERVER_ADMIN_PASSWORD"] = "stale"
        publish.load_configuration()
        self.assertEqual(os.environ["GEOSERVER_ADMIN_PASSWORD"], "test # password")
        self.assertEqual(os.environ["POSTGRES_PORT"], "5432")
        self.assertEqual(os.environ["POSTGRES_HOST"], "postgis")

    def test_missing_file_or_required_secret_fails_explicitly(self):
        with self.assertRaises(FileNotFoundError):
            publish.load_configuration()
        self.path.write_text("POSTGRES_USER=test\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "POSTGRES_PASSWORD"):
            publish.load_configuration()


if __name__ == "__main__":
    unittest.main()
