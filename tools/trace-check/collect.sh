#!/bin/sh
# Run a traced unitd with the libunit test application, send requests and
# keep the log.
# usage: collect.sh /path/to/traced-build processes requests parallel out.log
# The tree must be built as README.md says.  unitd listens on 127.0.0.1:8099.
set -eu

[ $# -eq 5 ] || { echo "usage: $0 src processes requests parallel out.log" >&2; exit 2; }
src=$(CDPATH='' cd -- "$1" && pwd)
d=$(mktemp -d)
chmod 755 "$d"
mkdir "$d/state"
: > "$d/trace.log"
chmod 666 "$d/trace.log"    # the router and the application drop privileges
pid=
trap '[ -z "$pid" ] || kill "$pid" 2>/dev/null; [ -z "$pid" ] || wait "$pid" || true; rm -rf "$d"' EXIT

NXT_FORMAL_TRACE="$d/trace.log" "$src/build/sbin/unitd" --no-daemon \
    --control "unix:$d/ctl.sock" --log "$d/unit.log" --pid "$d/unit.pid" \
    --statedir "$d/state" > "$d/out.log" 2>&1 &
pid=$!
sleep 1

curl -sf --unix-socket "$d/ctl.sock" -X PUT http://localhost/config -d '{
  "listeners": {"127.0.0.1:8099": {"pass": "applications/t"}},
  "applications": {"t": {"type": "external", "processes": '"$2"',
                         "executable": "'"$src"'/build/unit_app_test"}}
}' > /dev/null
sleep 0.5

seq "$3" | xargs -P "$4" -I{} curl -s -o /dev/null -w '%{http_code}\n' \
    http://127.0.0.1:8099/ | sort | uniq -c
sleep 0.3
cp "$d/trace.log" "$5"
