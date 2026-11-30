from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import dbt_operator, publish_geoserver

with DAG(
    dag_id="dbt_build",
    description="Construire et tester tous les modèles dbt puis publier GeoServer",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["dbt", "geoserver"],
) as dag:
    dbt_operator(["build"]) >> publish_geoserver()
