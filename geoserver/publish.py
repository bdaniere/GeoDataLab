import base64
import json
import logging
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

WORKSPACE = "geodatalab"
STORE = "postgis_viewer"
ROOT = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


def load_layers(directory: Path) -> list[dict[str, str]]:
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ValueError(f"No layer configuration found in {directory}")

    layers = []
    names = set()
    required = ("name", "title", "sql", "geometry")
    for path in files:
        try:
            layer = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid JSON in {path}: {error}") from error
        if not isinstance(layer, dict) or any(
            not isinstance(value, str) or not value.strip() for value in layer.values()
        ):
            raise ValueError(f"Invalid layer configuration in {path}")
        fields = required if "style" in layer else required + ("fill", "opacity", "stroke", "width")
        missing = [key for key in fields if key not in layer]
        if missing:
            raise ValueError(f"Missing fields in {path}: {', '.join(missing)}")
        if layer["name"] in names:
            raise ValueError(f"Duplicate layer name in {path}: {layer['name']}")
        names.add(layer["name"])
        layers.append(layer)
    return layers


def load_configuration() -> None:
    path = os.environ.get("GEODATALAB_ENV_FILE")
    if path:
        from dotenv import dotenv_values

        config_path = Path(path)
        if not config_path.is_file():
            raise FileNotFoundError("Private configuration file not found")
        values = dotenv_values(config_path)
        for name in (
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "POSTGRES_DB",
            "GEOSERVER_ADMIN_USER",
            "GEOSERVER_ADMIN_PASSWORD",
        ):
            value = values.get(name)
            if not value:
                raise ValueError(f"{name} is missing from the private configuration")
            os.environ[name] = value
    for name in (
        "GEOSERVER_URL",
        "GEOSERVER_ADMIN_USER",
        "GEOSERVER_ADMIN_PASSWORD",
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
    ):
        if not os.environ.get(name):
            raise ValueError(f"{name} is required to publish layers")


class GeoServer:
    def __init__(self) -> None:
        self.url = os.environ["GEOSERVER_URL"].rstrip("/") + "/rest"
        credentials = (
            f"{os.environ['GEOSERVER_ADMIN_USER']}:{os.environ['GEOSERVER_ADMIN_PASSWORD']}"
        )
        self.authorization = "Basic " + base64.b64encode(credentials.encode()).decode()

    def request(
        self,
        method: str,
        path: str,
        payload: bytes | None = None,
        content_type: str = "application/xml",
    ) -> None:
        request = Request(
            self.url + path,
            data=payload,
            method=method,
            headers={"Authorization": self.authorization, "Content-Type": content_type},
        )
        with urlopen(request, timeout=120):
            pass

    def exists(self, path: str) -> bool:
        try:
            self.request("GET", path)
        except HTTPError as error:
            if error.code == 404:
                return False
            raise
        return True


def xml_payload(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def feature_type(layer: dict[str, str]) -> bytes:
    root = ET.Element("featureType")
    for name, value in {
        "name": layer["name"],
        "nativeName": layer["name"],
        "title": layer["title"],
        "srs": "EPSG:2154",
        "enabled": "true",
    }.items():
        ET.SubElement(root, name).text = value
    metadata = ET.SubElement(root, "metadata")
    entry = ET.SubElement(metadata, "entry", key="JDBC_VIRTUAL_TABLE")
    table = ET.SubElement(entry, "virtualTable")
    for name, value in {
        "name": layer["name"],
        "sql": layer["sql"],
        "escapeSql": "true",
        "keyColumn": "id",
    }.items():
        ET.SubElement(table, name).text = value
    geometry = ET.SubElement(table, "geometry")
    for name, value in {"name": "geom", "type": layer["geometry"], "srid": "2154"}.items():
        ET.SubElement(geometry, name).text = value
    return xml_payload(root)


def polygon_style(layer: dict[str, str]) -> bytes:
    sld = "http://www.opengis.net/sld"
    ET.register_namespace("", sld)
    root = ET.Element(f"{{{sld}}}StyledLayerDescriptor", version="1.0.0")

    def add(parent: ET.Element, name: str, text: str | None = None) -> ET.Element:
        element = ET.SubElement(parent, f"{{{sld}}}{name}")
        element.text = text
        return element

    named = add(root, "NamedLayer")
    add(named, "Name", layer["name"])
    style = add(named, "UserStyle")
    add(style, "Title", layer["title"])
    rule = add(add(style, "FeatureTypeStyle"), "Rule")
    if "max_scale" in layer:
        add(rule, "MaxScaleDenominator", layer["max_scale"])
    polygon = add(rule, "PolygonSymbolizer")
    fill = add(polygon, "Fill")
    stroke = add(polygon, "Stroke")
    for parent, name, value in [
        (fill, "fill", layer["fill"]),
        (fill, "fill-opacity", layer["opacity"]),
        (stroke, "stroke", layer["stroke"]),
        (stroke, "stroke-width", layer["width"]),
    ]:
        ET.SubElement(parent, f"{{{sld}}}CssParameter", name=name).text = value
    return xml_payload(root)


def layer_style(layer: dict[str, str]) -> bytes:
    if "style" not in layer:
        return polygon_style(layer)
    directory = (ROOT / "styles").resolve()
    path = (directory / layer["style"]).resolve()
    if path.parent != directory or path.suffix != ".sld":
        raise ValueError(f"Style must be an SLD file in {directory}: {layer['style']}")
    payload = path.read_bytes()
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as error:
        raise ValueError(f"Invalid SLD in {path}: {error}") from error
    if root.tag != "{http://www.opengis.net/sld}StyledLayerDescriptor":
        raise ValueError(f"Invalid SLD root in {path}")
    return payload


def publish(server: GeoServer, layers: list[dict[str, str]]) -> None:
    styles = [layer_style(layer) for layer in layers]
    base = f"/workspaces/{WORKSPACE}"
    if not server.exists(base + ".json"):
        workspace = ET.Element("workspace")
        ET.SubElement(workspace, "name").text = WORKSPACE
        server.request("POST", "/workspaces", xml_payload(workspace))

    datastore = ET.Element("dataStore")
    ET.SubElement(datastore, "name").text = STORE
    parameters = ET.SubElement(datastore, "connectionParameters")
    for key, value in {
        "dbtype": "postgis",
        "host": os.environ["POSTGRES_HOST"],
        "port": os.environ["POSTGRES_PORT"],
        "database": os.environ["POSTGRES_DB"],
        "user": os.environ["POSTGRES_USER"],
        "passwd": os.environ["POSTGRES_PASSWORD"],
        "schema": "intermediate",
        "read only": "true",
        "Expose primary keys": "true",
    }.items():
        ET.SubElement(parameters, "entry", key=key).text = value
    store_path = base + f"/datastores/{STORE}"
    if server.exists(store_path + ".json"):
        server.request("PUT", store_path, xml_payload(datastore))
    else:
        server.request("POST", base + "/datastores", xml_payload(datastore))

    for layer, style in zip(layers, styles, strict=True):
        name = layer["name"]
        feature_path = store_path + f"/featuretypes/{name}"
        if server.exists(feature_path + ".json"):
            server.request("PUT", feature_path, feature_type(layer))
        else:
            server.request("POST", store_path + "/featuretypes", feature_type(layer))

        style_path = base + f"/styles/{name}"
        content_type = "application/vnd.ogc.sld+xml"
        if server.exists(style_path + ".json"):
            server.request("PUT", style_path, style, content_type)
        else:
            server.request("POST", base + f"/styles?name={name}", style, content_type)
        published_layer = ET.Element("layer")
        default_style = ET.SubElement(published_layer, "defaultStyle")
        ET.SubElement(default_style, "name").text = name
        ET.SubElement(default_style, "workspace").text = WORKSPACE
        server.request(
            "PUT", f"/layers/{WORKSPACE}:{name}", xml_payload(published_layer)
        )
        logger.info("Layer published: %s:%s", WORKSPACE, name)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        load_configuration()
        layers = load_layers(ROOT / "layers")
        publish(GeoServer(), layers)
    except HTTPError as error:
        logger.error(
            "Publication failed: GeoServer HTTP %s (%s). "
            "Check the GeoServer logs, fix the issue, then retry publication.",
            error.code,
            error.url,
        )
        return 1
    except (URLError, TimeoutError, OSError, KeyError, ValueError) as error:
        logger.error("Publication failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
