#!/bin/sh
set -eu

if [ "$#" -ne 0 ]; then
    echo "Usage: sh docker/stop.sh" >&2
    exit 2
fi

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
backup_dir=${GEODATALAB_BACKUP_DIR:-"$root/backups"}

if ! sh "$root/docker/postgres/backup.sh" "$backup_dir"; then
    echo "Sauvegarde echouee : GeoDataLab ne sera pas arrete." >&2
    exit 1
fi

exec sh "$root/docker/compose.sh" --profile tools stop
