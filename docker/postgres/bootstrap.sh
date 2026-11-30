#!/bin/sh
set -eu

: "${COMPOSE_PROJECT_NAME:?COMPOSE_PROJECT_NAME is required}"
: "${GEODATALAB_ROOT:?GEODATALAB_ROOT is required}"
: "${GEODATALAB_DB_ENV_FILE:?GEODATALAB_DB_ENV_FILE is required}"
: "${GEODATALAB_BACKUP_DIR:?GEODATALAB_BACKUP_DIR is required}"

backup_dir=${BOOTSTRAP_BACKUP_DIR:-/backups}
marker="$backup_dir/.bootstrap_${COMPOSE_PROJECT_NAME}.state"
lock="$backup_dir/.bootstrap_${COMPOSE_PROJECT_NAME}.lock"

exec 9>"$lock"
if ! flock -n 9; then
    echo "Une initialisation est déjà en cours pour ce projet." >&2
    exit 1
fi

if [ -e "$marker" ]; then
    echo "Une initialisation précédente est inachevée : $marker" >&2
    echo "Vérifiez la base et les exécutions Airflow avant de supprimer ce marqueur." >&2
    exit 1
fi

compose() {
    docker compose --env-file "$GEODATALAB_DB_ENV_FILE" \
        -f "$GEODATALAB_ROOT/docker/docker-compose.yml" "$@"
}

objects=$(compose exec -T postgis sh -c '
    exec psql -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
        SELECT
          (SELECT count(*) FROM pg_class c
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname !~ '\''^pg_'\'' AND n.nspname <> '\''information_schema'\''
             AND c.relkind IN ('\''r'\'', '\''p'\'', '\''v'\'', '\''m'\'', '\''f'\'', '\''S'\'')
             AND NOT EXISTS (
               SELECT 1 FROM pg_depend d
               WHERE d.classid = '\''pg_class'\''::regclass
                 AND d.objid = c.oid AND d.deptype = '\''e'\''
             ))
          +
          (SELECT count(*) FROM pg_proc p
           JOIN pg_namespace n ON n.oid = p.pronamespace
           WHERE n.nspname !~ '\''^pg_'\'' AND n.nspname <> '\''information_schema'\''
             AND NOT EXISTS (
               SELECT 1 FROM pg_depend d
               WHERE d.classid = '\''pg_proc'\''::regclass
                 AND d.objid = p.oid AND d.deptype = '\''e'\''
             ));
    "
')
case "$objects" in
    ''|*[!0-9]*) echo "Impossible de déterminer l'état de la base : $objects" >&2; exit 1 ;;
esac
if [ "$objects" -ne 0 ]; then
    echo "La base contient déjà des objets : aucune restauration ni ingestion automatique."
    exit 0
fi

archive=
for candidate in "$backup_dir"/geodatalab_*.dump; do
    [ -f "$candidate" ] || continue
    if [ -z "$archive" ] || [ "$candidate" -nt "$archive" ]; then
        archive=$candidate
    fi
done

if [ -n "$archive" ]; then
    printf 'restore %s\n' "$archive" > "$marker"
    echo "Base vide : restauration de $archive."
    sh "$GEODATALAB_ROOT/docker/postgres/restore.sh" "$archive" --main
    rm -- "$marker"
    echo "Restauration automatique terminée."
    exit 0
fi

run_id="bootstrap__$(date -u +%Y%m%dT%H%M%SZ)"
printf 'pipeline %s\n' "$run_id" > "$marker"
echo "Base vide et aucune archive : construction des images d'ingestion, dbt et publication."
compose --profile tools build ingestion dbt geoserver-publish

found=false
for attempt in $(seq 1 120); do
    if dags=$(compose exec -T airflow-scheduler airflow dags list --output plain); then
        if printf '%s\n' "$dags" | grep -q '^full_pipeline[[:space:]]'; then
            found=true
            break
        fi
    else
        echo "Airflow n'est pas encore prêt ; nouvelle vérification." >&2
    fi
    sleep 5
done
if [ "$found" != true ]; then
    echo "Le DAG full_pipeline n'a pas été découvert par Airflow." >&2
    exit 1
fi

compose exec -T airflow-scheduler airflow dags unpause full_pipeline
compose exec -T airflow-scheduler airflow dags trigger full_pipeline --run-id "$run_id"
echo "Pipeline $run_id déclenché ; suivi de son exécution."
while :; do
    state=$(compose exec -T airflow-scheduler airflow dags state full_pipeline "$run_id")
    case "$state" in
        success)
            rm -- "$marker"
            echo "Pipeline et sauvegarde terminés."
            exit 0
            ;;
        queued|running) sleep 10 ;;
        *) echo "Pipeline $run_id dans l'état inattendu ou en échec : $state" >&2; exit 1 ;;
    esac
done
