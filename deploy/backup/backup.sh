#!/bin/bash
# Nightly logical backup of the klara database (runs in the postgres:18 image).
#   backup.sh        -> loop: one dump per day at BACKUP_HOUR_UTC, keep BACKUP_KEEP_DAYS
#   backup.sh now    -> one dump immediately, then exit
# Connects over the shared unix socket, so it needs no network access to Postgres.
set -euo pipefail

export PGPASSWORD="$(cat "${PGPASSWORD_FILE:?}")"
DIR="${BACKUP_DIR:-/backups}"
KEEP="${BACKUP_KEEP_DAYS:-14}"
HOUR="${BACKUP_HOUR_UTC:-19}"

run_backup() {
  local ts file
  ts="$(date -u +%Y%m%dT%H%M%SZ)"
  file="$DIR/klara-$ts.dump"
  pg_dump --format=custom --compress=6 --file="$file.partial"
  mv "$file.partial" "$file"                       # only complete dumps get the final name
  find "$DIR" -name 'klara-*.dump' -mtime +"$KEEP" -delete
  echo "backup ok: $file ($(du -h "$file" | cut -f1))"
}

if [ "${1:-}" = "now" ]; then
  run_backup
  exit 0
fi

echo "backup scheduler: daily at ${HOUR}:00 UTC, keeping ${KEEP} days in $DIR"
while true; do
  now="$(date -u +%s)"
  next="$(date -u -d "today ${HOUR}:00" +%s)"
  [ "$next" -le "$now" ] && next="$(date -u -d "tomorrow ${HOUR}:00" +%s)"
  sleep $((next - now))
  run_backup || echo "backup FAILED at $(date -u)"
done
