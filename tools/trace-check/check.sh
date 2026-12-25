#!/bin/sh
# Is a log of unitd a behaviour of the round-trip model?
# usage: check.sh trace.log /path/to/freeunit-model [tla2tools.jar]
# exit 0: accepted, 1: rejected, 2: the check itself failed
set -eu

[ $# -ge 2 ] || { echo "usage: $0 trace.log freeunit-model [tla2tools.jar]" >&2; exit 2; }
jar=${3:-${TLA2TOOLS:?set TLA2TOOLS or pass the jar}}
[ -f "$jar" ] || { echo "no such file: $jar" >&2; exit 2; }
jar=$(CDPATH='' cd -- "$(dirname -- "$jar")" && pwd)/$(basename -- "$jar")
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp "$2/formal/tla/FreeUnitRoundTrip.tla" "$here/FreeUnitAppQueueTrace.tla" "$work/"
rev=$(git -C "$2" log -1 --format=%h -- formal/tla/FreeUnitRoundTrip.tla \
    2>/dev/null || true)
echo "model: FreeUnitRoundTrip.tla of freeunit-model ${rev:-unknown}"
python3 -I "$here/trace2tla.py" "$1" "$work" || exit 2

(cd "$work" && java -cp "$jar" tlc2.TLC -workers 1 \
    -config FreeUnitAppQueueTrace.cfg FreeUnitAppQueueTrace.tla) \
    > "$work/tlc.log" 2>&1 || true

grep -E 'distinct states found|Finished in' "$work/tlc.log" | tail -2

if grep -q 'Invariant NotAccepted is violated' "$work/tlc.log"; then
    echo "ACCEPTED: the model can produce this log"
    exit 0
fi

if grep -q 'Model checking completed. No error' "$work/tlc.log"; then
    echo "REJECTED: longest prefix the model can follow:"
    grep '"MATCHED"' "$work/tlc.log" | tail -1
    exit 1
fi

tail -40 "$work/tlc.log"
exit 2
