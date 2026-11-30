import hashlib
import re
from pathlib import Path

from airflow.providers.docker.operators.docker import DockerOperator
from geodatalab_tasks import check_source, ingestion, read_configuration


def configurations(config_dir: Path) -> list[tuple[str, str, str]]:
    files = sorted(config_dir.glob("*.json"))
    if not files:
        raise ValueError(f"Aucune configuration JSON dans {config_dir}")

    result = []
    for path in files:
        if not re.fullmatch(r"[a-z0-9_]+", path.stem):
            raise ValueError(f"Nom de fichier de configuration invalide : {path.name}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        config = read_configuration(path, digest)
        name = config["source"]["name"]
        if (
            not isinstance(name, str)
            or len(name) > 63
            or not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", name)
        ):
            raise ValueError(
                f"Nom de source incompatible avec le parallélisme : {path.name}"
            )
        if config["destination"].get("schema", "raw_data") != "raw_data":
            raise ValueError(f"Schéma non pris en charge par ce DAG : {path.name}")
        result.append((path.name, name, digest))
    return result


def create_ingestion_tasks(
    preparation: DockerOperator, configs: list[tuple[str, str, str]]
) -> list[DockerOperator]:
    previous_imports = []
    for config_name, source_name, digest in configs:
        task_suffix = Path(config_name).stem
        verification = check_source.override(task_id=f"verifier_{task_suffix}")(
            config_name, digest
        )
        import_task = ingestion(
            f"ingestion_{task_suffix}",
            config_name,
            pool_slots=1,
            expected_sha256=digest,
        )
        preparation >> verification >> import_task
        for previous_name, previous_task in previous_imports:
            if (
                source_name == previous_name
                or source_name.startswith(f"{previous_name}_")
                or previous_name.startswith(f"{source_name}_")
            ):
                previous_task >> import_task
        previous_imports.append((source_name, import_task))
    return [task for _, task in previous_imports]
