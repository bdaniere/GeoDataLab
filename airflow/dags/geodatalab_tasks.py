import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path

import requests
from airflow.providers.docker.operators.docker import DockerOperator
from airflow.sdk import literal, task
from docker.types import Mount


def read_configuration(config_path: Path, expected_sha256: str | None = None) -> dict:
    content = config_path.read_bytes()
    if expected_sha256 and hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ValueError(f"Configuration changed since DAG parsing: {config_path}")
    return json.loads(content)


@task(task_id="verifier_source", retries=2, retry_delay=timedelta(seconds=30))
def check_source(config_name: str, expected_sha256: str | None = None) -> None:
    config_path = Path("/opt/airflow/ingestion-config") / config_name
    source = read_configuration(config_path, expected_sha256)["source"]
    if source["type"] != "http":
        raise ValueError(f"Unsupported source type: {source['type']}")
    response = requests.head(source["location"], allow_redirects=True, timeout=30)
    response.raise_for_status()


def ingestion_operator(
    task_id: str, command: list[str], *, pool_slots: int
) -> DockerOperator:
    return DockerOperator(
        task_id=task_id,
        image=os.environ["GEODATALAB_INGESTION_IMAGE"],
        command=command,
        network_mode=os.environ["GEODATALAB_NETWORK"],
        environment={
            "POSTGRES_HOST": "postgis",
            "POSTGRES_PORT": "5432",
            "GEODATALAB_ENV_FILE": "/run/secrets/geodatalab_config",
        },
        # Prevent Airflow from treating the host .env path as a Jinja template.
        mounts=literal(
            [
                Mount(
                    source=f"{os.environ['GEODATALAB_ROOT']}/ingestion/config",
                    target="/app/ingestion/config",
                    type="bind",
                    read_only=True,
                ),
                Mount(
                    source=os.environ["GEODATALAB_DB_ENV_FILE"],
                    target="/run/secrets/geodatalab_config",
                    type="bind",
                    read_only=True,
                ),
            ]
        ),
        mount_tmp_dir=False,
        auto_remove="force",
        do_xcom_push=False,
        retries=0,
        pool="geodatalab_pipeline",
        pool_slots=pool_slots,
    )


def ingestion(
    task_id: str,
    config_name: str,
    *,
    pool_slots: int = 2,
    expected_sha256: str | None = None,
) -> DockerOperator:
    command = [
        "python",
        "run_ingestion.py",
        "--config",
        f"/app/ingestion/config/{config_name}",
    ]
    if expected_sha256:
        command.extend(["--config-sha256", expected_sha256])
    return ingestion_operator(task_id, command, pool_slots=pool_slots)


def prepare_ingestions() -> DockerOperator:
    return ingestion_operator(
        "preparer_ingestions", ["python", "prepare_ingestion.py"], pool_slots=2
    )


def dbt_operator(command: list[str]) -> DockerOperator:
    root = os.environ["GEODATALAB_ROOT"]
    return DockerOperator(
        task_id="construire_et_tester_dbt",
        image=os.environ["GEODATALAB_DBT_IMAGE"],
        entrypoint=["python", "/usr/config/dbt/run_with_env.py"],
        command=command,
        network_mode=os.environ["GEODATALAB_NETWORK"],
        environment={
            "DBT_PROFILES_DIR": "/usr/config/dbt",
            "DBT_TARGET_PATH": "/tmp/dbt/target",
            "DBT_LOG_PATH": "/tmp/dbt/logs",
        },
        mounts=literal(
            [
                Mount(
                    source=f"{root}/dbt", target="/usr/app", type="bind", read_only=True
                ),
                Mount(
                    source=f"{root}/config/dbt",
                    target="/usr/config/dbt",
                    type="bind",
                    read_only=True,
                ),
                Mount(
                    source=os.environ["GEODATALAB_DB_ENV_FILE"],
                    target="/run/secrets/geodatalab_config",
                    type="bind",
                    read_only=True,
                ),
            ]
        ),
        mount_tmp_dir=False,
        auto_remove="force",
        do_xcom_push=False,
        retries=0,
        pool="geodatalab_pipeline",
        pool_slots=2,
    )


def publish_geoserver() -> DockerOperator:
    root = os.environ["GEODATALAB_ROOT"]
    return DockerOperator(
        task_id="publier_geoserver",
        image=f"{os.environ['GEODATALAB_COMPOSE_PROJECT']}-geoserver-publish:latest",
        entrypoint=["python", "-B", "/usr/config/geoserver/publish.py"],
        command=[],
        network_mode=os.environ["GEODATALAB_NETWORK"],
        environment={
            "GEODATALAB_ENV_FILE": "/run/secrets/geodatalab_config",
            "GEOSERVER_URL": "http://geoserver:8080/geoserver",
            "POSTGRES_HOST": "postgis",
            "POSTGRES_PORT": "5432",
        },
        mounts=literal(
            [
                Mount(
                    source=f"{root}/geoserver",
                    target="/usr/config/geoserver",
                    type="bind",
                    read_only=True,
                ),
                Mount(
                    source=os.environ["GEODATALAB_DB_ENV_FILE"],
                    target="/run/secrets/geodatalab_config",
                    type="bind",
                    read_only=True,
                ),
            ]
        ),
        mount_tmp_dir=False,
        auto_remove="force",
        do_xcom_push=False,
        retries=0,
        pool="geodatalab_pipeline",
        pool_slots=2,
    )


def backup_database() -> DockerOperator:
    root = os.environ["GEODATALAB_ROOT"]
    return DockerOperator(
        task_id="backup_database",
        image="docker:27.5.1-cli",
        command=literal(["sh", f"{root}/docker/postgres/backup.sh", "/backups"]),
        user=f"{os.environ['GEODATALAB_HOST_UID']}:{os.environ['GEODATALAB_DOCKER_GID']}",
        environment={
            "COMPOSE_PROJECT_NAME": os.environ["GEODATALAB_COMPOSE_PROJECT"],
            "GEODATALAB_DB_ENV_FILE": "/run/secrets/geodatalab_config",
            "DOCKER_CONFIG": "/tmp/docker-config",
        },
        mounts=literal(
            [
                Mount(source=root, target=root, type="bind", read_only=True),
                Mount(
                    source=os.environ["GEODATALAB_BACKUP_DIR"],
                    target="/backups",
                    type="bind",
                ),
                Mount(
                    source=os.environ["GEODATALAB_DB_ENV_FILE"],
                    target="/run/secrets/geodatalab_config",
                    type="bind",
                    read_only=True,
                ),
                Mount(
                    source="/var/run/docker.sock",
                    target="/var/run/docker.sock",
                    type="bind",
                ),
            ]
        ),
        mount_tmp_dir=False,
        auto_remove="force",
        do_xcom_push=False,
        retries=0,
        pool="geodatalab_pipeline",
        pool_slots=2,
    )
