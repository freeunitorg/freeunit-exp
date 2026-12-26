#!/bin/sh
# pytest.sh TREE TEST_FILE... : the project's own tests on a copy of t/TREE
W=$(cd "$(dirname "$0")/.." && pwd); T=$1; shift
docker run --rm --init -v "$W/t/$T:/src:ro" fu-alog-a sh -c '
cp -a /src /w; cd /w; export CFLAGS="-g -O1"
./configure --no-ipv6 --debug --state=/tmp/st --control=unix:/tmp/c.sock --log=/tmp/u.log --pid=/tmp/u.pid --modulesdir=/w/build/lib/unit/modules >/tmp/cfg.log 2>&1 && ./configure python --config=python3-config >>/tmp/cfg.log 2>&1 && make -j2 unitd python3 >/tmp/mk.log 2>&1 || { tail -20 /tmp/mk.log; exit 1; }
chmod -R a+rwX /w; python3 -m pytest -q --no-header -p no:cacheprovider "$@" 2>&1 | grep -aE "^(FAILED|ERROR|E  |=+ .*(passed|failed))" | cut -c1-250 | tail -40' x "$@"
