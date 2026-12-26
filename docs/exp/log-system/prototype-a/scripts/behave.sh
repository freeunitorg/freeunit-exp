#!/bin/sh
# behave.sh OUTFILE TEST[:N] MODE...  : one locked run.  "frozen" makes an ext4 on a loop device (needs --privileged).
W=$(cd "$(dirname "$0")/.." && pwd); O=$1; shift; mkdir -p "$W/data"; X=
case "$1" in frozen*) X="--privileged";; esac
flock WORK/measure.lock docker run --rm $X --init --tmpfs /small:size=1m -v "$W/bin:/bin-a:ro" -v "$W/scripts:/s:ro" -v "$W/data:/data" fu-alog-a sh -c '
gcc -O2 -pthread -o /tmp/load /s/load.c 2>/dev/null
case "$1" in frozen*) dd if=/dev/zero of=/tmp/d.img bs=1M count=64 2>/dev/null; mkfs.ext4 -q /tmp/d.img; mkdir -p /frz; mount -o loop /tmp/d.img /frz || exit 1;; esac
python3 -I /s/behave.py "$@"; case "$1" in frozen*) fsfreeze -u /frz 2>/dev/null; umount /frz;; esac' x "$@" | tee -a "$W/out/$O"
