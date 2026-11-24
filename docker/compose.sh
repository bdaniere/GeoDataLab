#!/bin/sh
set -eu

GEODATALAB_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
GEODATALAB_DB_ENV_FILE=${GEODATALAB_DB_ENV_FILE:-"$GEODATALAB_ROOT/docker/.env"}
GEODATALAB_BACKUP_DIR=${GEODATALAB_BACKUP_DIR:-"$GEODATALAB_ROOT/backups"}
GEODATALAB_HOST_UID=$(id -u)
DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)

export GEODATALAB_ROOT GEODATALAB_DB_ENV_FILE GEODATALAB_BACKUP_DIR GEODATALAB_HOST_UID DOCKER_GID

mkdir -p -m 700 -- "$GEODATALAB_BACKUP_DIR"

exec docker compose --env-file "$GEODATALAB_DB_ENV_FILE" \
    -f "$GEODATALAB_ROOT/docker/docker-compose.yml" "$@"
