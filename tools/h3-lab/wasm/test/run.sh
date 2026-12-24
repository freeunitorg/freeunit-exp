#!/bin/sh
# run.sh [VARIANT]...: protocol checks, loss, late answers, small socket buffer
L=$(cd "$(dirname "$0")/../.." && pwd); W=$L/wasm; p=${P:-17040}; k="$L/lab/cert.pem $L/lab/key.pem"
py=$W/out/venv/bin/python; hl="timeout 60 $L/bin/h2load --h3"
sum() { grep -E "^(requests|finished|Lab)" | tr '\n' ' '; echo; }
[ $# -gt 0 ] || set -- rust wasm-hostcrypto wasm-softcrypto
for v in "$@"; do
  t=wasm; [ "$v" = rust ] && t=native
  echo "=== $v"
  for e in LAB_GSO=1 "LAB_GSO=0 LAB_GRO=0"; do
    env $e $L/bin/lab-$v $p $k 2>/tmp/run.log & s=$!
    sleep 4
    echo "-- $e"; timeout 200 $py -I $W/test/h3test.py $p | grep -vE "^ok"
    $L/bin/udprelay $((p+1)) $p --loss 2 --delay-ms 2 >/tmp/relay.log & r=$!
    sleep 0.2
    $hl -c 20 -m 20 -n 4000 https://127.0.0.1:$((p+1))/20000 | sum
    kill $r; wait $r
    kill $s; wait $s; echo "exit $?"; cat /tmp/run.log | grep -v "^{\"tag\|ready"
  done
  gcc -O1 -g -I$L/lab -o $W/out/late-$v $W/test/late.c $L/lab/lab_util.c $W/out/$v.o \
    "$W/target/$t/release/liblabhost.a" -lpthread -ldl -lm -lgcc_s || exit 1
  $W/out/late-$v $p $k 2>/tmp/run.log & s=$!
  sleep 4
  echo "-- late answers"; $hl -c 50 -m 100 -n 100000 https://127.0.0.1:$p/500 | sum
  $hl -c 200 -m 10 -D 1 https://127.0.0.1:$p/500 | sum
  $hl -c 100 -m 100 -n 100000000 https://127.0.0.1:$p/5000 >/dev/null & c=$!; sleep 0.7; pkill -9 -P $c h2load; wait $c 2>/dev/null
  $hl -c 4 -m 10 -n 1000 https://127.0.0.1:$p/500 | sum
  kill $s; wait $s; echo "exit $?"; cat /tmp/run.log | cut -c1-200
done
