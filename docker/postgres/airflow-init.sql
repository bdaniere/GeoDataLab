\getenv airflow_password AIRFLOW_DB_PASSWORD

SELECT format('CREATE ROLE geodatalab_airflow LOGIN PASSWORD %L', :'airflow_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'geodatalab_airflow')
\gexec

SELECT 'CREATE DATABASE geodatalab_airflow OWNER geodatalab_airflow'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'geodatalab_airflow')
\gexec

DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_database
        WHERE datname = 'geodatalab_airflow'
          AND pg_get_userbyid(datdba) <> 'geodatalab_airflow'
    ) THEN
        RAISE EXCEPTION 'Database geodatalab_airflow already exists with a different owner';
    END IF;
END
$$;
