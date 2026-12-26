#!/bin/sh
# round.sh OUTFILE SECS CELL...  : one locked round in one container.  Appends JSON lines to out/OUTFILE.
W=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift
L=WORK/measure.lock
mkdir -p "$W/data"
flock $L docker run --rm --shm-size 2g -v "$W/bin:/bin-a:ro" -v "$W/scripts:/s:ro" -v "$W/data:/data" fu-alog-a sh -c '
gcc -O2 -pthread -o /tmp/load /s/load.c 2>/dev/null; exec python3 -I /s/bench.py "$@"' x "$@" | tee -a "$W/out/$O"
