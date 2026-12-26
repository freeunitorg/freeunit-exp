#!/bin/sh
# modes.sh OUTFILE LOAD SECS MODE...   (FMT, DEST, REQ from the environment) : one locked round
W=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift; mkdir -p "$W/data"
flock WORK/measure.lock docker run --rm --shm-size 2g -e FMT -e DEST -e REQ -e BIN -v "$W/bin:/bin-a:ro" -v "$W/scripts:/s:ro" -v "$W/data:/data" fu-alog-a sh -c '
gcc -O2 -pthread -o /tmp/load /s/load.c 2>/dev/null; exec python3 -I /s/modes.py "$@"' x "$@" | tee -a "$W/out/$O"
