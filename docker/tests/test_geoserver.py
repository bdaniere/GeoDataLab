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
        limits = {
            "adresses": "25000",
            "ban": "25000",
            "batiments": "25000",
            "iris": "400000",
            "parcelles": "50000",
        }
        for layer in self.layers:
            with self.subTest(layer=layer["name"]):
                style = ET.fromstring(publish.layer_style(layer))
                scale = style.findtext(".//s:MaxScaleDenominator", namespaces=namespace)
                self.assertEqual(scale, limits.get(layer["name"]))
                self.assertEqual(style.attrib["version"], "1.0.0")
                symbolizer = "PointSymbolizer" if layer["geometry"] == "Point" else "PolygonSymbolizer"
                self.assertIsNotNone(style.find(f".//s:{symbolizer}", namespace))

    def test_generated_style_remains_available_without_sld_file(self):
        layer = {
            "name": "example", "title": "Example", "fill": "#ffffff",
            "opacity": "0.5", "stroke": "#000000", "width": "1", "max_scale": "25000",
        }
        style = ET.fromstring(publish.layer_style(layer))
        namespace = {"s": "http://www.opengis.net/sld"}
        self.assertEqual(style.findtext(".//s:MaxScaleDenominator", namespaces=namespace), "25000")
        self.assertIsNotNone(style.find(".//s:PolygonSymbolizer", namespace))

    def test_custom_styles_are_uploaded_and_assigned_to_their_layers(self):
        for layer in self.layers:
            if "style" not in layer:
                continue
            with self.subTest(layer=layer["name"]):
                server = Mock(spec=publish.GeoServer)
                server.exists.return_value = True
                publish.publish(server, [layer])
                calls = server.request.call_args_list
                self.assertEqual(calls[2].args[2], (ROOT / "styles" / layer["style"]).read_bytes())
                self.assertEqual(calls[2].args[3], "application/vnd.ogc.sld+xml")
                assigned = ET.fromstring(calls[3].args[2])
                self.assertEqual(assigned.findtext("defaultStyle/name"), layer["name"])
                self.assertEqual(assigned.findtext("defaultStyle/workspace"), "geodatalab")

    def test_address_layers_publish_point_geometry_and_non_audit_attributes(self):
        for layer in self.layers:
            if layer["name"] not in ("adresses", "ban"):
                continue
            with self.subTest(layer=layer["name"]):
                table = ET.fromstring(publish.feature_type(layer)).find("metadata/entry/virtualTable")
                self.assertEqual(table.findtext("geometry/type"), "Point")
                self.assertIn("adresse", table.findtext("sql"))
                self.assertIn("commune_id LIKE '69%'", table.findtext("sql"))
                self.assertNotIn("created_at", table.findtext("sql"))
                self.assertNotIn("updated_at", table.findtext("sql"))


if __name__ == "__main__":
    unittest.main()
