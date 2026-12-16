#!/bin/sh
# Validate a FreeUnit config with a real unitd: PUT it to the control socket
# and print FreeUnit's answer.  On an error, print the JSON path that
# FreeUnit names in "location.path" and the value at that path.
#
#   scripts/validate.sh [--socket PATH] [--test-ports BASE] [--test-log]
#                       CONFIG.json
#
#   --socket PATH      control socket (default: $UNIT_SOCKET, or the one of
#                      scripts/run-unitd.sh: scratch/run/c.sock)
#   --test-ports BASE  before the PUT, move the listeners to 127.0.0.1:BASE,
#                      BASE+1, ... so an unprivileged unitd can bind them
#   --test-log         before the PUT, move "access_log" to a temporary
#                      file, so a missing log folder does not fail the PUT
#
# Exit codes:
#   0  200: FreeUnit applied the config
#   1  usage error, or no answer from the socket
#   4  400: FreeUnit refused the config (schema error or invalid JSON)
#   5  500 or another status: the config is valid but did not apply
#      (for example a port in use or a missing document root)
#
# A 200 means "applied", not only "valid": FreeUnit binds the listeners and
# starts the application.  This is a PUT to /config, so it replaces the
# config of that unitd.  Use a throwaway unitd, never a production one.
set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
sock=${UNIT_SOCKET:-$here/scratch/run/c.sock}
ports=
testlog=

while [ $# -gt 1 ]; do
    case "$1" in
    --socket) sock=$2; shift 2 ;;
    --test-ports) ports=$2; shift 2 ;;
    --test-log) testlog=1; shift ;;
    *) echo "unknown option $1" >&2; exit 1 ;;
    esac
done
[ $# -eq 1 ] || { echo "usage: validate.sh [--socket PATH] [--test-ports BASE] [--test-log] CONFIG.json" >&2; exit 1; }

conf=$1
case "$conf" in /*) ;; *) conf="$PWD/$conf" ;; esac
[ -r "$conf" ] || { echo "cannot read $conf" >&2; exit 1; }
command -v curl > /dev/null || { echo "curl is needed" >&2; exit 1; }
command -v node > /dev/null || { echo "node is needed" >&2; exit 1; }

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

if [ -n "$ports$testlog" ]; then
    node "$here/scripts/test-config.mjs" "$conf" "${ports:--}" \
        "${testlog:+$work/access.log}" > "$work/config.json"
    conf="$work/config.json"
fi

# A unix socket path must be short.  Connect from the socket's folder with
# a relative path.
sockdir=$(dirname "$sock")
sockname=$(basename "$sock")
[ -S "$sock" ] || { echo "no control socket at $sock (start one with scripts/run-unitd.sh)" >&2; exit 1; }

code=$(cd "$sockdir" && curl -sS -o "$work/answer.json" -w '%{http_code}' \
        -X PUT --unix-socket "$sockname" --data-binary @"$conf" \
        http://localhost/config) || { echo "no answer from $sock" >&2; exit 1; }

node "$here/scripts/show-answer.mjs" "$code" "$work/answer.json" "$conf"

case "$code" in
200) exit 0 ;;
400) exit 4 ;;
*) exit 5 ;;
esac
