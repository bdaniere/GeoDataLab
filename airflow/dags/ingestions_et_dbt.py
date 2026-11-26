from datetime import datetime

from airflow.sdk import DAG
from geodatalab_tasks import check_source, dbt_energy, ingestion

with DAG(
    dag_id="ingestions_et_dbt",
    description="Trois ingestions séquentielles, puis construction et tests dbt",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 0},
    tags=["ingestion", "dbt", "apprentissage"],
) as dag:
    chaleur = "consommation_froid_chaud_iris_2025.json"
    gaz = "consommation_gaz_iris_2025.json"
    electricite = "consommation_electricite_iris_2025.json"

    (
        check_source.override(task_id="verifier_chaleur")(chaleur)
        >> ingestion("ingestion_chaleur", chaleur)
        >> check_source.override(task_id="verifier_gaz")(gaz)
        >> ingestion("ingestion_gaz", gaz)
        >> check_source.override(task_id="verifier_electricite")(electricite)
        >> ingestion("ingestion_electricite", electricite)
        >> dbt_energy()
    )
