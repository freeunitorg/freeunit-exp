#!/bin/bash
# check.sh BIN PORT CPU: quick functional test of a standalone server.
cd "$(dirname "$0")" || exit 1
b=$1; p=$2; taskset -c $3 bin/$b $p lab/cert.pem lab/key.pem 2>/tmp/$b.log & S=$!; sleep 0.7
for a in "-n 2000 -c 4 -m 10 /0" "-n 20000 -c 8 -m 100 /100" "-n 60 -c 3 -m 5 /1000000" "-n 200 -c 200 -m 1 /100" "-n 4 -c 1 -m 1 /10485760"; do
 kill -0 $S 2>/dev/null || { echo "$b DEAD"; break; }
 u=${a##* }; echo "$b $a: $(timeout 20 bin/h2load --h3 -t 1 ${a% *} https://127.0.0.1:$p$u 2>&1 | grep -E 'finished|^requests' | tr '\n' ' ')"
done
kill $S; wait $S; tail -3 /tmp/$b.log | cut -c1-600
