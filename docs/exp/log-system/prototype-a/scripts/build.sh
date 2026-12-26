#!/bin/sh
# build.sh <tree dir under t/> <binary name> [extra cc flags] [extra configure flags]
# Builds a copy of the tree in a container; result: bin/<name>/unitd (and build/tests if --tests is given)
set -e
W=$(cd "$(dirname "$0")/.." && pwd)
T=$1; N=$2; X=${3:-}; C=${4:-}
mkdir -p "$W/bin/$N"
docker run --rm -v "$W/t/$T:/src:ro" -v "$W/bin/$N:/out" -e X="$X" -e C="$C" -e PY="${PY:-}" -e T="${TESTS:-}" fu-alog-a sh -c '
cp -a /src /w; cd /w
export CFLAGS="-g -O2 -fno-omit-frame-pointer $X"
./configure --no-ipv6 --cc-opt="-g" --state=/tmp/st --control=unix:/tmp/c.sock --log=/tmp/u.log --pid=/tmp/u.pid --modulesdir=/out/modules --modules=/out/modules $C >/tmp/cfg.log 2>&1 || { tail -20 /tmp/cfg.log; exit 1; }
[ -n "$PY" ] && ./configure python --config=python3-config >>/tmp/cfg.log 2>&1
make -j2 unitd ${T:+tests} ${PY:+python3} >/tmp/mk.log 2>&1 || { grep -m20 -A6 -E "error|undefined" /tmp/mk.log || tail -20 /tmp/mk.log; exit 1; }
grep -c "warning:" /tmp/mk.log | sed "s/^/warnings: /"
put() { cp "$1" "$2.new" && mv -f "$2.new" "$2" || exit 1; }
put $(find build -name unitd -type f | head -1) /out/unitd
[ -n "$T" ] && put build/tests /out/tests
[ -n "$PY" ] && { mkdir -p /out/modules; for m in $(find build -name "*.unit.so"); do put $m /out/modules/$(basename $m); done; }
ls -la /out/unitd; chmod -R a+rX /out'
