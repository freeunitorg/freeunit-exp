#!/bin/sh
# Start or stop a throwaway unitd for validation.  It keeps all its files
# in ./scratch/run/ (git-ignored) and uses the control socket
# scratch/run/c.sock.  unitd is started from inside that folder with a
# relative socket path: an absolute socket path longer than about 100 bytes
# fails with "bind(...) failed (22: Invalid argument)".
#
#   scripts/run-unitd.sh start PATH/TO/unitd [MODULES_DIR]
#   scripts/run-unitd.sh stop
#
# Without MODULES_DIR unitd uses its built-in modules directory.  Without
# the PHP module, a config with "type": "php" answers 400 "The module to
# run "php" is not found among the available application modules."
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
run="$here/scratch/run"

case "${1:-}" in
start)
    unitd=${2:?usage: run-unitd.sh start PATH/TO/unitd [MODULES_DIR]}
    case "$unitd" in /*) ;; *) unitd="$PWD/$unitd" ;; esac
    mods=${3:-}
    if [ -n "$mods" ]; then
        case "$mods" in /*) ;; *) mods="$PWD/$mods" ;; esac
    fi
    mkdir -p "$run/state" "$run/tmp"
    cd "$run"
    if [ -f u.pid ] && kill -0 "$(cat u.pid)" 2> /dev/null; then
        echo "unitd already runs (pid $(cat u.pid))"
        exit 0
    fi
    rm -f c.sock
    set -- --no-daemon --user "$(id -un)" --control unix:c.sock \
        --pid "$run/u.pid" --statedir "$run/state" --tmpdir "$run/tmp" \
        --log "$run/u.log"
    if [ -n "$mods" ]; then set -- "$@" --modulesdir "$mods"; fi
    "$unitd" "$@" > /dev/null 2>&1 &
    i=0
    while [ ! -S c.sock ] && [ $i -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
    if [ ! -S c.sock ]; then
        echo "unitd did not start; see scratch/run/u.log" >&2
        exit 1
    fi
    echo "unitd runs; control socket: scratch/run/c.sock"
    ;;
stop)
    if [ -f "$run/u.pid" ]; then
        kill "$(cat "$run/u.pid")" 2> /dev/null || true
        echo "unitd stopped"
    fi
    ;;
*)
    echo "usage: run-unitd.sh start PATH/TO/unitd [MODULES_DIR] | stop" >&2
    exit 1
    ;;
esac
