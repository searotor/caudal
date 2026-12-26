#!/bin/sh
# Container entry point (SPEC 11, THREAT_MODEL CON-E1).
#
# Standalone image: already runs as UID 10001 (USER caudal); this only starts the application.
# Add-on image: starts as root only to give /data to UID 10001 (``chown -h`` never follows a
# symbolic link). Everything else runs through ``drop.sh`` as UID 10001 with no capabilities and
# no_new_privs (D-04, F5-M2): root never opens a file that the application could have replaced.
# Nothing is restored by itself: no add-on backup ever held a database in ``snapshot/``, so one
# found there is old, and with the database missing the application stops (``E_DB_MISSING``).
set -eu
umask 077

HERE="$(dirname "$0")"
if [ "$(id -u)" = "0" ]; then
    DATA="${CAUDAL_DATA_DIR:-/data}"
    chown -hR 10001:10001 "$DATA"
fi
exec "$HERE/drop.sh" "$@"
