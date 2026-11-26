from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import backup_database

with DAG(
    dag_id="backup_database",
    description="Sauvegarde manuelle de la base PostGIS",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["backup", "apprentissage"],
) as dag:
    backup_database()
