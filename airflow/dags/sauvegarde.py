import os
from datetime import datetime

from airflow.providers.docker.operators.docker import DockerOperator
from airflow.sdk import DAG, literal
from docker.types import Mount

root = os.environ["GEODATALAB_ROOT"]
with DAG(
    dag_id="sauvegarde_postgis",
    description="Sauvegarde manuelle de la base PostGIS",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["sauvegarde", "apprentissage"],
) as dag:
    DockerOperator(
        task_id="sauvegarder",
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
        pool="geodatalab_pipeline",
        pool_slots=2,
    )
