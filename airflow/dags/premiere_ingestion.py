from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import ingestion, verifier_source

with DAG(
    dag_id="premiere_ingestion",
    description="Ingestion manuelle des consommations de chaleur et de froid",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["ingestion", "apprentissage"],
) as dag:
    config = "consommation_froid_chaud_iris_2025.json"
    verifier_source(config) >> ingestion("telecharger_et_importer", config)
