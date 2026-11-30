import os
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2] / "geoserver"
sys.path.insert(0, str(ROOT))

import publish


class GeoServerPublicationTests(unittest.TestCase):
    def setUp(self):
        self.layers = publish.load_layers(ROOT / "layers")
        self.environment = {
            "GEOSERVER_URL": "http://geoserver:8080/geoserver",
            "GEOSERVER_ADMIN_USER": "test",
            "GEOSERVER_ADMIN_PASSWORD": "test",
            "POSTGRES_HOST": "postgis",
            "POSTGRES_PORT": "5432",
            "POSTGRES_DB": "test",
            "POSTGRES_USER": "test",
            "POSTGRES_PASSWORD": "test",
        }
        self.patch_environment = patch.dict(os.environ, self.environment, clear=True)
        self.patch_environment.start()
        self.addCleanup(self.patch_environment.stop)

    def test_only_not_found_is_treated_as_missing_resource(self):
        server = publish.GeoServer()
        for status in (404, 401, 500):
            with self.subTest(status=status):
                error = HTTPError(server.url, status, "error", {}, None)
                with patch.object(server, "request", side_effect=error):
                    if status == 404:
                        self.assertFalse(server.exists("/workspaces/geodatalab.json"))
                    else:
                        with self.assertRaises(HTTPError):
                            server.exists("/workspaces/geodatalab.json")

    def test_initial_publication_creates_resources_and_rerun_updates_them(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                server = Mock(spec=publish.GeoServer)
                server.exists.return_value = existing
                publish.publish(server, self.layers[:1])
                calls = server.request.call_args_list
                methods = [call.args[0] for call in calls]
                if existing:
                    self.assertEqual(methods, ["PUT", "PUT", "PUT", "PUT"])
                else:
                    self.assertEqual(methods, ["POST", "POST", "POST", "POST", "PUT"])
                datastore = ET.fromstring(calls[0 if existing else 1].args[2])
                parameters = {
                    entry.get("key"): entry.text
                    for entry in datastore.findall("connectionParameters/entry")
                }
                self.assertEqual(parameters["read only"], "true")
                self.assertEqual(parameters["port"], "5432")
                self.assertEqual(parameters["schema"], "intermediate")

    def test_failure_stops_publication_instead_of_continuing_to_other_layers(self):
        server = Mock(spec=publish.GeoServer)
        server.exists.return_value = True
        server.request.side_effect = HTTPError("http://geoserver", 500, "error", {}, None)
        with self.assertRaises(HTTPError):
            publish.publish(server, self.layers)
        server.request.assert_called_once()

    def test_sql_view_round_trips_without_publishing_technical_audit_fields(self):
        for layer in self.layers:
            with self.subTest(layer=layer["name"]):
                payload = ET.fromstring(publish.feature_type(layer))
                table = payload.find("metadata/entry/virtualTable")
                self.assertEqual(table.findtext("sql"), layer["sql"])
                self.assertEqual(table.findtext("keyColumn"), "id")
                self.assertEqual(table.findtext("geometry/srid"), "2154")
                self.assertNotIn("SELECT *", layer["sql"].upper())
                self.assertNotIn("updated_by", layer["sql"])

    def test_detailed_layer_styles_enforce_server_side_scale_limits(self):
        namespace = {"s": "http://www.opengis.net/sld"}
        for layer in self.layers:
            with self.subTest(layer=layer["name"]):
                style = ET.fromstring(publish.polygon_style(layer))
                scale = style.findtext(".//s:MaxScaleDenominator", namespaces=namespace)
                self.assertEqual(scale, layer.get("max_scale"))
                self.assertIsNotNone(style.find(".//s:PolygonSymbolizer", namespace))


if __name__ == "__main__":
    unittest.main()
