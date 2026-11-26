from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import backup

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
    backup()
