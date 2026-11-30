from datetime import datetime
from pathlib import Path

from airflow.sdk import DAG
from geodatalab_tasks import (
    backup_database,
    dbt_operator,
    prepare_ingestions,
    publish_geoserver,
)
from ingestion_helpers import configurations, create_ingestion_tasks

with DAG(
    dag_id="full_pipeline",
    description="Ingérer les sources, construire dbt, publier et sauvegarder",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    max_active_tasks=2,
    default_args={"retries": 0},
    tags=["ingestion", "dbt", "geoserver", "backup"],
) as dag:
    imports = create_ingestion_tasks(
        prepare_ingestions(), configurations(Path("/opt/airflow/ingestion-config"))
    )
    build = dbt_operator(["build"])
    for import_task in imports:
        import_task >> build
    build >> backup_database()
    build >> publish_geoserver()
