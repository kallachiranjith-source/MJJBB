#!/bin/sh
# Daily compressed pg_dump with retention. Copy /backups off the server (e.g. to object
# storage with server-side encryption); a backup on the same disk is not a backup.
set -eu
while true; do
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  pg_dump -h db -U littlelearning -d littlelearning -Fc -f "/backups/ll-$ts.dump.tmp" \
    && mv "/backups/ll-$ts.dump.tmp" "/backups/ll-$ts.dump" \
    && echo "backup ok: ll-$ts.dump" || echo "backup FAILED at $ts" >&2
  find /backups -name 'll-*.dump' -mtime +"${BACKUP_KEEP_DAYS:-14}" -delete
  sleep 86400
done
