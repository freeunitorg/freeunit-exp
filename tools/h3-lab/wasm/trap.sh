#!/bin/sh
# trap.sh [VARIANT]: a trap in the guest must not end the process.
L=$(cd "$(dirname "$0")/.." && pwd); v=${1:-wasm-hostcrypto}; p=${P:-17030}; u=https://127.0.0.1:$p
LAB_TRAP=1 LAB_EPOCH=1 LAB_WASM_MB=64 $L/bin/lab-$v $p $L/lab/cert.pem $L/lab/key.pem 2>/tmp/trap.log & s=$!
sleep 3
ok() { timeout 20 $L/bin/h2load --h3 -c 4 -m 10 -n 1000 $u/100 | grep ^requests; }
ok
for t in trap oob spin oom; do
  # A client with work in progress sees its connections die.
  timeout 20 $L/bin/h2load --h3 -D 4 -c 8 -m 8 $u/1000 > /tmp/trap-bg.log 2>&1 & b=$!
  sleep 1
  timeout 3 $L/bin/h2load --h3 -c 1 -m 1 -n 1 $u/$t >/dev/null 2>&1
  echo "--- /$t: same pid $(kill -0 $s && echo alive), then new connections:"; ok
  wait $b; grep -E "^(requests|Lab)" /tmp/trap-bg.log
done
grep VmRSS /proc/$s/status
kill $s; wait $s; echo "exit code $?"; cat /tmp/trap.log
