#!/bin/sh
# cell.sh <tree> <threads> <fmt> <secs> [ENV=VALUE ...]   -- inside the container, one measurement cell.
# fmt: nolog | text | obj | semconv | text-null | obj-null | semconv-null | text2 (short 2-field format)
# Prints one line: tree threads fmt env rps bad cpu_ns_per_req writes_per_req csw_per_req lines lost
T=$1; TH=$2; F=$3; S=$4; shift 4
E="$*"; [ -z "$E" ] && E=-
U=/w/$T/build/sbin/unitd; M=/w/$T/build/lib/unit/modules
CL=${CLIENTS:-3}; CO=${CONNS:-40}; ROUTE=${ROUTE:-ret}
pkill -x unitd 2>/dev/null; sleep 0.2
mkdir -p /tmp/st /tmp/app /tmp/ststats; rm -f /tmp/ststats/*; find /tmp/st -type f -delete; rm -f /tmp/c.sock /tmp/access.log /tmp/u.log
[ -f /tmp/app/wsgi.py ] || printf 'def application(e, s):\n    s("200 OK", [("Content-Length", "2")])\n    return [b"ok"]\n' > /tmp/app/wsgi.py
P=/tmp/access.log; case $F in *-null) P=/dev/null; F=${F%-null};; esac
OBJ='{"remote_addr":"$remote_addr","time_local":"$time_local","request_line":"$request_line","status":"$status","body_bytes_sent":"$body_bytes_sent","referer":"$header_referer","user_agent":"$header_user_agent"}'
case $F in
  nolog)   LOG='';;
  text)    if [ -n "$ALOG" ]; then LOG="\"access_log\":{\"path\":\"$P\",$ALOG},"; else LOG="\"access_log\":\"$P\","; fi;;
  text2)   LOG="\"access_log\":{\"path\":\"$P\",\"format\":\"\$request_uri \$status\"},";;
  obj)     LOG="\"access_log\":{\"path\":\"$P\",\"format\":$OBJ${ALOG:+,$ALOG}},";;
  semconv) LOG="\"access_log\":{\"path\":\"$P\",\"format\":\"json\"${ALOG:+,$ALOG}},";;
  *) echo "bad fmt $F"; exit 1;;
esac
RO=''; [ -n "$ROUTEOFF" ] && RO=',"access_log":false'
PASS='"pass":"routes"'; ACT='"return":200'; [ "$ROUTE" = app ] && ACT='"pass":"applications/a"'
printf '{%s"settings":{"listen_threads":%s},"listeners":{"127.0.0.1:8080":{%s}},"routes":[{"action":{%s%s}}],"applications":{"a":{"type":"python","path":"/tmp/app","module":"wsgi","processes":4}}}' "$LOG" "$TH" "$PASS" "$ACT" "$RO" > /tmp/conf.json
env "$@" $U --no-daemon --user root --group root --modulesdir $M --control unix:/tmp/c.sock --statedir /tmp/st --log /tmp/u.log --pid /tmp/u.pid >/tmp/u.out 2>&1 &
UP=$!
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do [ -S /tmp/c.sock ] && break; sleep .1; done
python3 - <<'PY'
import socket
b=open('/tmp/conf.json','rb').read(); s=socket.socket(socket.AF_UNIX); s.connect('/tmp/c.sock')
s.sendall(b'PUT /config HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n'%len(b)+b); r=s.recv(4096)
if b'success' not in r: print('CONFIG FAILED', r)
PY
R=$(ps -eo pid,args | awk '/unit: router/&&!/awk/{print $1;exit}')
snap() { cat /proc/$R/task/*/schedstat | awk '{c+=$1} END{printf "%d ", c}'; awk '/syscw/{printf "%d ", $2}' /proc/$R/io; cat /proc/$R/task/*/status | awk '/ctxt_switches/{c+=$2} END{printf "%d\n", c}'; }
fsnap() { awk '/^cpu /{printf "%d ", ($2+$3+$4+$7+$8)*10000}' /proc/stat; awk '{printf "%d\n", $1/1000}' /sys/fs/cgroup/cpuacct/cpuacct.usage; }
FA=$(fsnap); A=$(snap); L=$(${LOAD:-/tmp/load2} 8080 $CL $CO $S); B=$(snap); FB=$(fsnap)
# CPUs used by processes outside this container during the load window
FOREIGN=$(echo "$FA $FB" | awk -v s="$S" '{printf "%.2f", (($3-$1)-($4-$2))/1e6/s}')
LOST=$(python3 - <<'PY'
import socket,re
s=socket.socket(socket.AF_UNIX); s.connect('/tmp/c.sock')
s.sendall(b'GET /status HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n'); r=b''
while True:
    d=s.recv(65536)
    if not d: break
    r+=d
m=re.search(rb'"lost":\s*(\d+)', r); w=re.search(rb'"written":\s*(\d+)', r); print((m.group(1).decode() if m else '-')+' '+(w.group(1).decode() if w else '-'))
PY
)
kill -${STOPSIG:-QUIT} $UP; wait $UP 2>/dev/null
LINES=-; [ -f /tmp/access.log ] && LINES=$(wc -l < /tmp/access.log)
AL=''; [ -f /tmp/ststats/al-$R ] && AL=$(awk '{printf " allocs/record=%.2f alloc_bytes/record=%.0f", $2/$1, $3/$1}' /tmp/ststats/al-$R)
ST=''; [ -f /tmp/ststats/$R ] && ST=$(awk '{c[$1]=$2; n[$1]=$3} END{ if (n[0]>0) for (i=0;i<32;i++) if (n[i]>0) printf " st%d=%.0f/%.0f", i, c[i]/n[0]/2.1, n[i]/n[0]}' /tmp/ststats/$R)
set -- $LOST; LOST=$1; WR=$2
set -- $L; RPS=$2; BAD=$4; P50=${6:--}; P99=${8:--}; P999=${10:--}; MAXUS=${12:--}; TOT=${14:-0}
echo "$A $B" | awk -v t="$T" -v th="$TH" -v f="$F" -v p="$P" -v e="$E" -v rps="$RPS" -v bad="$BAD" -v s="$S" -v ln="$LINES" -v lost="$LOST" -v st="$ST$AL" -v wr="$WR" -v p50="$P50" -v p99="$P99" -v p999="$P999" -v mx="$MAXUS" -v tot="$TOT" -v al="${ALOG:-}${ROUTEOFF:+ route-off}" -v fo="$FOREIGN" '{n=(tot>0?tot:rps*s); printf "%s th=%s fmt=%s%s env=%s rps=%d bad=%d cpu_ns/req=%.0f writes/req=%.3f csw/req=%.4f reqs=%d lines=%s lost=%s written=%s p50=%s p99=%s p999=%s max=%s foreign=%s alog=[%s]%s\n", t, th, f, (p=="/dev/null"?"-null":""), e, rps, bad, ($4-$1)/n, ($5-$2)/n, ($6-$3)/n, n, ln, lost, wr, p50, p99, p999, mx, fo, al, st}'
