#!/bin/sh
cd "$1" || exit 1
python3 /l/patch.py || exit 1
export CFLAGS="-g -O2 -fno-omit-frame-pointer"
./configure --no-ipv6 --cc-opt="-g -Wno-error" --state=/tmp/st --control=unix:/tmp/c.sock --log=/tmp/u.log --pid=/tmp/u.pid --modulesdir=/w/build/lib/unit/modules --modules=/w/build/lib/unit/modules >/tmp/cfg.log 2>&1 || { tail /tmp/cfg.log; exit 1; }
./configure python --config=python3-config >>/tmp/cfg.log 2>&1
make -j4 all python3 >/tmp/mk.log 2>&1 || { grep -m9 -A3 error /tmp/mk.log; exit 1; }
gcc -O2 -pthread -o /tmp/load /l/load.c 2>/dev/null
mkdir -p /tmp/app; printf 'def application(e, s):\n    s("200 OK", [("Content-Length", "2")])\n    return [b"ok"]\n' > /tmp/app/wsgi.py
U=$(find build -name unitd -type f | head -1); M=$(dirname $(find build -name '*.unit.so' | head -1)); chmod -R a+rwX /tmp/app /w 2>/dev/null
one() { # name lthreads route log clients conns
  mkdir -p /tmp/ls /tmp/st; chmod 777 /tmp/ls; find /tmp/ls /tmp/st -type f -delete
  LOG=''; [ "$4" = log ] && LOG='"access_log":"/tmp/access.log",'
  P=return; [ "$3" = app ] && PASS='"pass":"applications/a"' || PASS='"pass":"routes"'
  printf '{%s"settings":{"listen_threads":%s},"listeners":{"127.0.0.1:8080":{%s}},"routes":[{"action":{"return":200}}],"applications":{"a":{"type":"python","path":"/tmp/app","module":"wsgi","processes":4}}}' "$LOG" "$2" "$PASS" > /tmp/conf.json
  $U --no-daemon --user root --group root --modulesdir $PWD/$M --control unix:/tmp/c.sock --state /tmp/st --statedir /tmp/st --log /tmp/u.log --pid /tmp/u.pid >/tmp/u.out 2>&1 & 
  UP=$!
  for i in 1 2 3 4 5 6 7 8 9 10; do [ -S /tmp/c.sock ] && break; sleep .3; done
  python3 - <<'PY'
import socket
b=open('/tmp/conf.json','rb').read(); s=socket.socket(socket.AF_UNIX); s.connect('/tmp/c.sock')
s.sendall(b'PUT /config HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n'%len(b)+b); r=s.recv(4096); 
if b'success' not in r and b'200' not in r: print(r)
PY
  R=$(ps -eo pid,args | awk '/unit: router/&&!/awk/{print $1;exit}')
  c0=$(awk '{print $14+$15}' /proc/$R/stat); L=$(/tmp/load 8080 $5 $6 8); c1=$(awk '{print $14+$15}' /proc/$R/stat)
  echo "### $1 threads=$2 log=$4: $L router_cpu_s=$(echo "($c1-$c0)/100" | bc -l 2>/dev/null | cut -c1-5 || echo $((c1-c0))) ticks=$((c1-c0))"
  kill -TERM $UP; wait $UP 2>/dev/null
  if [ -s /tmp/ls/$R ]; then sort -k5 -nr /tmp/ls/$R > /tmp/s; while read k a calls cont ns mx sp y; do [ $calls -gt 500 ] || [ $cont -gt 0 ] || continue
     echo "$k calls=$calls cont=$cont wait_us=$((ns/1000)) max_us=$((mx/1000)) spins=$sp yields=$y $(addr2line -fse $U 0x$a | tr '\n' ' ')"; done < /tmp/s | head -14
  else echo "no stats for router $R"; ls /tmp/ls; tail -5 /tmp/u.out /tmp/u.log; fi
}
one return 4 ret log 3 40
one app 1 app log 3 40
one app 4 app nolog 3 40
one app 4 app log 3 40
one app 16 app log 3 40
