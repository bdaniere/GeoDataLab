#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo "Usage: sh docker/postgres/restore.sh FICHIER_DUMP geodatalab_restore_NOM|--main" >&2
    exit 2
fi

dump=$1
database=$2
if [ "$database" != "--main" ]; then
    case "$database" in
        geodatalab_restore_*) ;;
        *) echo "Le nom doit commencer par geodatalab_restore_." >&2; exit 2 ;;
    esac
    case "$database" in
        *[!a-z0-9_]*) echo "Nom de base invalide : utilisez uniquement a-z, 0-9 et _." >&2; exit 2 ;;
    esac
    if [ "${#database}" -gt 63 ] || [ "$database" = "geodatalab_restore_" ]; then
        echo "Nom de base invalide ou trop long." >&2
        exit 2
    fi
fi
if [ ! -r "$dump" ]; then
    echo "Sauvegarde illisible : $dump" >&2
    exit 1
fi

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
env_file=${GEODATALAB_DB_ENV_FILE:-"$root/docker/.env"}

docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis pg_restore --list < "$dump" > /dev/null

if [ "$database" = "--main" ]; then
    echo "Restauration de la base métier configurée ; les objets présents dans l'archive seront remplacés."
    if ! docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
        exec -T postgis sh -c '
            test "$POSTGRES_DB" != geodatalab_airflow || {
                echo "La base Airflow ne peut pas être restaurée comme base métier." >&2
                exit 1
            }
            exec pg_restore --single-transaction --exit-on-error --clean --if-exists \
                --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB"
        ' < "$dump"; then
        echo "Restauration échouée ; vérifiez la base et les journaux PostgreSQL." >&2
        exit 1
    fi
    echo "Restauration de la base métier terminée."
    exit 0
fi

docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis sh -c '
        if [ "$1" = "$POSTGRES_DB" ]; then
            echo "La base de restauration ne doit pas être la base source." >&2
            exit 1
        fi
        exec createdb -U "$POSTGRES_USER" -- "$1"
    ' _ "$database"

if ! docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis sh -c \
    'exec pg_restore --exit-on-error --no-owner --no-acl -U "$POSTGRES_USER" -d "$1"' _ "$database" < "$dump"; then
    echo "Restauration échouée ; la base $database peut être partielle et a été conservée." >&2
    exit 1
fi

docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis sh -c \
    'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "SELECT PostGIS_Version(), ST_AsText(ST_SetSRID(ST_Point(1, 2), 2154)) AS controle_spatial;" -c "SELECT schemaname, count(*) AS tables FROM pg_tables WHERE schemaname IN ('\''raw_data'\'', '\''staging'\'', '\''intermediate'\'') GROUP BY schemaname ORDER BY schemaname;"' _ "$database"

printf 'Restauration terminée dans la base distincte : %s\n' "$database"
