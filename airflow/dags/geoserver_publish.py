from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import publish_geoserver

with DAG(
    dag_id="geoserver_publish",
    description="Manually Publish GeoServer Layers from PostGIS",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["geoserver"],
) as dag:
    publish_geoserver()
