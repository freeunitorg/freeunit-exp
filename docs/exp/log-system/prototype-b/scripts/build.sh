#!/bin/sh
# build.sh <tree> [extra cc-opt]  -- inside the container.
# Copies /src/<tree> (read-only mount) to /w/<tree> and builds unitd + python3 module.
# Same flags as locks/run2.sh, with 2 make jobs.
T=$1; X=$2
mkdir -p /w/$T && tar -C /src/$T --exclude=./build --exclude=./.git -cf - . | tar -C /w/$T -xf - || exit 1
cd /w/$T || exit 1
export CFLAGS="-g -O2 -fno-omit-frame-pointer"
if [ ! -f build/Makefile ] || [ "$3" = reconf ]; then
./configure --no-ipv6 --cc-opt="-g -Wno-error $X" --state=/tmp/st --control=unix:/tmp/c.sock --log=/tmp/u.log --pid=/tmp/u.pid --modulesdir=/w/$T/build/lib/unit/modules >/tmp/cfg-$T.log 2>&1 || { tail /tmp/cfg-$T.log; exit 1; }
./configure python --config=python3-config >>/tmp/cfg-$T.log 2>&1
fi
make -j2 all python3 >/tmp/mk-$T.log 2>&1 || { grep -m9 -B2 -A6 'error' /tmp/mk-$T.log; exit 1; }
echo "built $T: $(find build -name unitd -type f | head -1) warnings=$(grep -c 'warning:' /tmp/mk-$T.log)"
[ -x /tmp/load ] || gcc -O2 -pthread -o /tmp/load /l/load.c
