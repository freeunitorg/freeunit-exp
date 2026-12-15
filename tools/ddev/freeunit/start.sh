#!/usr/bin/env bash
#ddev-generated
# Runs FreeUnit in the foreground as a DDEV web_extra_daemon.
#
# DDEV starts the web container as your own user, so unitd runs
# unprivileged: the PHP processes run as you, like php-fpm does in DDEV.
# Each start renders .ddev/freeunit/drupal.json into the state directory, so
# the file in .ddev/ is always what runs.
#
#   start.sh           start unitd
#   start.sh --render  print the rendered configuration (used by
#                      "ddev freeunit reload")
set -eu -o pipefail

FU_DIR=/tmp/freeunit
CONFIG_SRC=${FREEUNIT_CONFIG:-/mnt/ddev_config/freeunit/drupal.json}

render() {
    # Drop comment lines and fill in the paths of this project.
    local docroot="/var/www/html${DDEV_DOCROOT:+/${DDEV_DOCROOT}}"
    sed -e '/^[[:space:]]*#/d' \
        -e "s|@DOCROOT@|${docroot}|g" \
        -e "s|@PHP_VERSION@|${DDEV_PHP_VERSION}|g" \
        "${CONFIG_SRC}"
}

if [ "${1:-}" = "--render" ]; then
    render
    exit 0
fi

mkdir -p "${FU_DIR}/state" "${FU_DIR}/run"
render > "${FU_DIR}/state/conf.json"
rm -f "${FU_DIR}/run/control.sock"

# unitd opens its log by path, and reopening the inherited stdout pipe can
# fail with EACCES.  Log to a file and copy it to stdout for "ddev logs";
# "exec" keeps this PID for unitd, so tail --pid=$$ ends with it.
: > "${FU_DIR}/unit.log"
tail --pid=$$ -n +1 -F "${FU_DIR}/unit.log" 2>/dev/null &

exec /usr/local/sbin/unitd --no-daemon \
    --user "$(id -un)" --group "$(id -gn)" \
    --control "unix:${FU_DIR}/run/control.sock" \
    --pid "${FU_DIR}/run/unit.pid" \
    --statedir "${FU_DIR}/state" \
    --tmpdir /tmp \
    --modulesdir /usr/local/lib/freeunit/modules \
    --log "${FU_DIR}/unit.log"
