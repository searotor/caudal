#!/bin/sh
# Run a command as UID 10001 with no capabilities (D-04, THREAT_MODEL CON-E1, F5-M2).
#
# The add-on image starts as root and the Supervisor runs the backup hooks (`backup_pre`,
# `backup_post`) inside it with the image user. Everything that touches /data, a directory the
# application owns, goes through here so that no root code ever follows what a compromised
# application planted there. Already unprivileged (standalone image): just runs the command.
set -eu
umask 077

if [ "$(id -u)" = "0" ]; then
    exec setpriv --reuid=10001 --regid=10001 --clear-groups \
        --inh-caps=-all --bounding-set=-all --no-new-privs -- "$@"
fi
exec "$@"
