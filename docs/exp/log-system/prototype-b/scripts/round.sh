#!/bin/sh
# round.sh <rot> <secs> <load> [<load> ...]   -- inside the container.
# load: ret:<threads> or app:<threads>.  Runs the 8 cells of the decision table for each load,
# in an order rotated by <rot>, so that a drift of the machine does not favour one mode.
# Cells: off, route-off, sync, async-drop, async-wait, batch (proto binary), master-log twice (A/A).
# Other jobs use this machine.  A cell starts when processes outside this container use
# less than QUIET CPUs, and it is repeated once if they used more than DIRTY CPUs during the load.
ROT=$1; S=$2; shift 2; LOADS="$*"
QUIET=${QUIET:-0.25}; DIRTY=${DIRTY:-0.30}
fsnap() { awk '/^cpu /{printf "%d ", ($2+$3+$4+$7+$8)*10000}' /proc/stat; awk '{printf "%d\n", $1/1000}' /sys/fs/cgroup/cpuacct/cpuacct.usage; }
T0=$(date +%s)
# One group must stay under 2 minutes of the lock: no more waiting or repeating after BUDGET seconds.
BUDGET=${BUDGET:-75}
quiet() { i=0; while [ $i -lt 12 ] && [ $(( $(date +%s) - T0 )) -lt $BUDGET ]; do a=$(fsnap); sleep 0.4; b=$(fsnap); f=$(echo "$a $b" | awk '{printf "%.2f", (($3-$1)-($4-$2))/1e6/0.4}'); [ "$(echo "$f $QUIET" | awk '{print ($1<$2)}')" = 1 ] && return 0; i=$((i+1)); done; return 1; }
run() {
  R=${2%%:*}; TH=${2##*:}
  case $1 in
    off)        ROUTE=$R /s/cell.sh proto $TH nolog $S;;
    route-off)  ROUTE=$R ROUTEOFF=1 /s/cell.sh proto $TH text $S;;
    sync)       ROUTE=$R ALOG='"write":"sync"' /s/cell.sh proto $TH text $S;;
    async-drop) ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto $TH text $S;;
    async-wait) ROUTE=$R ALOG='"on_full":"wait"' /s/cell.sh proto $TH text $S;;
    batch)      ROUTE=$R ALOG='"write":"batch"' /s/cell.sh proto $TH text $S;;
    async-0)    ROUTE=$R ALOG='"flush_interval":0' /s/cell.sh proto $TH text $S;;
    async-256k) ROUTE=$R ALOG='"buffer_size":262144' /s/cell.sh proto $TH text $S;;
    st-text)    ROUTE=$R /s/cell.sh master-st $TH text $S NXT_ST_MASK=0;;
    st-text-13) ROUTE=$R /s/cell.sh master-st $TH text $S NXT_ST_MASK=8192;;
    st-text-14) ROUTE=$R /s/cell.sh master-st $TH text $S NXT_ST_MASK=16384;;
    st-text-15) ROUTE=$R /s/cell.sh master-st $TH text $S NXT_ST_MASK=32768;;
    st-obj)     ROUTE=$R /s/cell.sh master-st $TH obj $S NXT_ST_MASK=0;;
    st-sem)     ROUTE=$R /s/cell.sh pr196-st $TH semconv $S NXT_ST_MASK=0;;
    m-nolog)    ROUTE=$R /s/cell.sh master $TH nolog $S;;
    v3-async)   ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto-v3 $TH text $S;;
    v3-async2)  ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto-v3 $TH text $S;;
    async-drop2) ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto $TH text $S;;
    ps-text-sync)  ROUTE=$R ALOG='"write":"sync"' /s/cell.sh proto-st $TH text $S NXT_ST_MASK=0;;
    ps-text-async) ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto-st $TH text $S NXT_ST_MASK=0;;
    ps-obj)        ROUTE=$R ALOG='"write":"async"' /s/cell.sh proto-st $TH obj $S NXT_ST_MASK=0;;
    ps-obj-c)      ROUTE=$R ALOG='"write":"async","compiled":true' /s/cell.sh proto-st $TH obj $S NXT_ST_MASK=0;;
    ps-sem-c)      ROUTE=$R ALOG='"write":"async","compiled":true' /s/cell.sh proto-st $TH semconv $S NXT_ST_MASK=0;;
    ps-sem-c-sync) ROUTE=$R ALOG='"write":"sync","compiled":true' /s/cell.sh proto-st $TH semconv $S NXT_ST_MASK=0;;
    inline)     ROUTE=$R ALOG='"write":"inline"' /s/cell.sh proto $TH text $S;;
    inline-wait) ROUTE=$R ALOG='"write":"inline","on_full":"wait"' /s/cell.sh proto $TH text $S;;
    async-1ms)  ROUTE=$R ALOG='"flush_interval":0.001' /s/cell.sh proto $TH text $S;;
    async-10ms) ROUTE=$R ALOG='"flush_interval":0.01' /s/cell.sh proto $TH text $S;;
    async-1m)   ROUTE=$R ALOG='"buffer_size":1048576' /s/cell.sh proto $TH text $S;;
    m-obj)      ROUTE=$R /s/cell.sh master $TH obj $S;;
    p-obj)      ROUTE=$R ALOG='"write":"sync"' /s/cell.sh proto $TH obj $S;;
    p-obj-c)    ROUTE=$R ALOG='"write":"sync","compiled":true' /s/cell.sh proto $TH obj $S;;
    p-obj-ci)   ROUTE=$R ALOG='"write":"inline","compiled":true' /s/cell.sh proto $TH obj $S;;
    p-obj-ca)   ROUTE=$R ALOG='"write":"async","compiled":true' /s/cell.sh proto $TH obj $S;;
    pr196)      ROUTE=$R /s/cell.sh pr196 $TH semconv $S;;
    p-sem-c)    ROUTE=$R ALOG='"write":"sync","compiled":true' /s/cell.sh proto $TH semconv $S;;
    p-sem-ci)   ROUTE=$R ALOG='"write":"inline","compiled":true' /s/cell.sh proto $TH semconv $S;;
    p-sem-ca)   ROUTE=$R ALOG='"write":"async","compiled":true' /s/cell.sh proto $TH semconv $S;;
    m-text)     ROUTE=$R /s/cell.sh master $TH text $S;;
    p-text-i)   ROUTE=$R ALOG='"write":"inline"' /s/cell.sh proto $TH text $S;;
    master-a|master-b) ROUTE=$R /s/cell.sh master $TH text $S;;
    *) $1 $TH;;
  esac
}
cell() { # name load
  for try in 1 2; do
    quiet; o=$(run $1 $2)
    f=$(echo "$o" | sed -n 's/.* foreign=\([0-9.-]*\).*/\1/p')
    d=$(echo "$f $DIRTY" | awk '{print ($1>=$2)}')
    echo "mode=$1 load=$2 dirty=$d $o"
    [ "$d" = 0 ] && break
    [ $(( $(date +%s) - T0 )) -ge $BUDGET ] && break
  done
}
ORDER=${CELLS:-"off route-off sync async-drop async-wait batch master-a master-b"}
i=0; while [ $i -lt $ROT ]; do set -- $ORDER; f=$1; shift; ORDER="$* $f"; i=$((i+1)); done
for L in $LOADS; do for m in $ORDER; do cell $m $L; done; done
