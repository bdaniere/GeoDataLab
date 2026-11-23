#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: sh docker/postgres/backup.sh REPERTOIRE_SAUVEGARDE" >&2
    exit 2
fi

root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
env_file=${GEODATALAB_DB_ENV_FILE:-"$root/docker/.env"}
backup_dir=$1
umask 077
mkdir -p -- "$backup_dir"
backup_dir=$(CDPATH= cd -- "$backup_dir" && pwd)
tmp=$(mktemp "$backup_dir/geodatalab_$(date -u +%Y%m%dT%H%M%SZ)_XXXXXX")
trap 'rm -f -- "$tmp"' EXIT HUP INT TERM

docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' > "$tmp"

docker compose --env-file "$env_file" -f "$root/docker/docker-compose.yml" \
    exec -T postgis pg_restore --list < "$tmp" > /dev/null

final="$tmp.dump"
ln -- "$tmp" "$final"
rm -- "$tmp"
trap - EXIT HUP INT TERM
printf 'Sauvegarde créée : %s\n' "$final"
