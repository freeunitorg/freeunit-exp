#!/bin/sh
# table.sh <rounds> <secs>  -- on the host.  The decision table: each load of each round in its own lock period.
W=$(cd $(dirname $0)/.. && pwd); LK=$W/../measure.lock; mkdir -p $W/out/table
R=${1:-3}; S=${2:-3}; r=${START:-1}
while [ $r -le $R ]; do
  for L in ${LOADS:-ret:1 ret:4 ret:8 app:4}; do
    flock $LK docker exec -e CELLS="$CELLS" -e QUIET="${QUIET:-0.25}" -e DIRTY="${DIRTY:-0.30}" alog-b /s/round.sh $(( (r - 1) % 8 )) $S $L >> $W/out/table/${TAG:-t}-$r.txt 2>&1
  done
  r=$((r+1))
done
