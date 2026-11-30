from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import dbt_operator

with DAG(
    dag_id="dbt_build",
    description="Construire et tester tous les modèles dbt",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["dbt"],
) as dag:
    dbt_operator(["build"])
