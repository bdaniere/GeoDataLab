from contextlib import closing

import psycopg2
from geodatalab_ingestion.core.ingestion_history import IngestionHistory
from geodatalab_ingestion.loaders.geographic.ogr_loader import OgrLoader


def main() -> None:
    environment = OgrLoader()._get_database_environment()
    with (
        closing(
            psycopg2.connect(
                host=environment["PGHOST"],
                port=environment["PGPORT"],
                dbname=environment["PGDATABASE"],
                user=environment["PGUSER"],
                password=environment["PGPASSWORD"],
            )
        ) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        cursor.execute("CREATE SCHEMA IF NOT EXISTS raw_data")

    IngestionHistory(environment).initialize()
    print("Schémas et historique d'ingestion prêts.")


if __name__ == "__main__":
    main()
