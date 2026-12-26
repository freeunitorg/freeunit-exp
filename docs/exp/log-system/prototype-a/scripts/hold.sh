#!/bin/bash
# hold.sh OUTFILE COMMAND... : one lock period and one container; each COMMAND is a shell line, its JSON lines go to out/OUTFILE.
# The lock is given back when other work, outside the lock, takes more than 30 % of one CPU.
W=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift; mkdir -p "$W/data"
L=WORK/measure.lock
busy() { awk '/^cpu /{print $2+$3+$4+$7+$8+$9}' /proc/stat; }
export W O; export -f busy
while :; do
  flock $L bash -c 'a=$(busy); sleep 1; b=$(busy); [ $((b - a)) -gt 30 ] && exit 77
  S=$(date +%s); docker run --rm --init --shm-size 2g --tmpfs /small:size=1m -v "$W/bin:/bin-a:ro" -v "$W/scripts:/s:ro" -v "$W/data:/data" fu-alog-a sh -c "
gcc -O2 -pthread -o /tmp/load /s/load.c 2>/dev/null; for c in \"\$@\"; do sh -c \"\$c\"; done" x "$@" >> "$W/out/$O"; echo "$(date +%T) $O hold $(($(date +%s) - S)) s"' x "$@"
  [ $? = 77 ] || break; sleep 12
done
