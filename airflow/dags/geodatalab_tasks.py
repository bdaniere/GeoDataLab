import json
import os
from datetime import timedelta
from pathlib import Path

import requests
from airflow.providers.docker.operators.docker import DockerOperator
from airflow.sdk import literal, task
from docker.types import Mount


@task(retries=2, retry_delay=timedelta(seconds=30))
def verifier_source(config_name: str) -> None:
    config_path = Path("/opt/airflow/ingestion-config") / config_name
    with config_path.open(encoding="utf-8") as file:
        source = json.load(file)["source"]
    if source["type"] != "http":
        raise ValueError(f"Unsupported source type: {source['type']}")
    response = requests.head(source["location"], allow_redirects=True, timeout=30)
    response.raise_for_status()


def ingestion(task_id: str, config_name: str) -> DockerOperator:
    return DockerOperator(
        task_id=task_id,
        image=os.environ["GEODATALAB_INGESTION_IMAGE"],
        command=[
            "python",
            "run_ingestion.py",
            "--config",
            f"/app/ingestion/config/{config_name}",
        ],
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
    )


def dbt_staging() -> DockerOperator:
    root = os.environ["GEODATALAB_ROOT"]
    return DockerOperator(
        task_id="construire_et_tester_staging",
        image=os.environ["GEODATALAB_DBT_IMAGE"],
        entrypoint=["python", "/usr/config/dbt/run_with_env.py"],
        command=["build", "--select", "stg_consommation_froid_chaud_iris_2025"],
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
    )
