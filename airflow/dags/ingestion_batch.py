from datetime import datetime
from pathlib import Path

from airflow.sdk import DAG
from geodatalab_tasks import prepare_ingestions
from ingestion_helpers import configurations, create_ingestion_tasks

with DAG(
    dag_id="ingestion_batch",
    description="Ingérer les configurations JSON avec deux imports simultanés maximum",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    max_active_tasks=2,
    tags=["ingestion", "apprentissage"],
) as dag:
    create_ingestion_tasks(
        prepare_ingestions(), configurations(Path("/opt/airflow/ingestion-config"))
    )
