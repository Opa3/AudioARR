#!/bin/sh
# Start AudioARR as an unprivileged user.
#
# Like the other YAMS services, the container is started as root and switches to PUID/PGID
# before the application runs. Started with an explicit `user:` it skips that step.
set -eu

umask "${UMASK:-022}"

if [ "$(id -u)" != "0" ]; then
    exec "$@"
fi

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
case "${PUID}${PGID}" in
    *[!0-9]*)
        echo "PUID and PGID must be numeric (got PUID=${PUID} PGID=${PGID})" >&2
        exit 64
        ;;
esac

config_dir="${AUDIOARR_CONFIG_DIR:-/config}"
mkdir -p "${config_dir}"
# Only the config directory is ever chowned. Media folders are never touched here.
if [ "$(stat -c '%u:%g' "${config_dir}")" != "${PUID}:${PGID}" ]; then
    chown -R "${PUID}:${PGID}" "${config_dir}"
fi

# No program started from here can get more rights again (sudo, setuid files).
exec setpriv --reuid "${PUID}" --regid "${PGID}" --clear-groups --inh-caps=-all --no-new-privs "$@"
