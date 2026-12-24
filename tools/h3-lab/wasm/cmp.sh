#!/bin/sh
# cmp.sh: quick table, server on cpu 0, client on cpus 2,3
L=$(cd "$(dirname "$0")/.." && pwd); p=${P:-17020}
for v in ${V:-ossl35 rust wasm-hostcrypto wasm-softcrypto}; do
  env $E taskset -c 0 $L/bin/lab-$v $p $L/lab/cert.pem $L/lab/key.pem 2>/tmp/cmp-$v.log & s=$!
  sleep ${WAIT:-3.5}
  for z in ${Z:-0 100 10000 1000000}; do
    a=$(awk '{print $14+$15}' /proc/$s/stat)
    r=$(taskset -c 2,3 timeout 60 $L/bin/h2load --h3 -D 3 --warm-up-time 1 -c ${C:-8} -m ${M:-16} -t ${T:-2} $H https://127.0.0.1:$p/$z)
    b=$(awk '{print $14+$15}' /proc/$s/stat)
    printf '%-18s %8s %s %s cpu=%s%% %s\n' $v $z "$(echo "$r"|sed -n 's/^finished in //p')" "$(echo "$r"|sed -n 's/^requests:.*\( [0-9]* failed\).*/\1/p')" $(( (b-a)/4 )) "$(echo "$r"|awk '/^request  /{print "p50",$5}')"
  done
  kill $s; wait $s; tail -2 /tmp/cmp-$v.log
done
