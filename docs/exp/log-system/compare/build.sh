b(){ t=$1; mkdir -p /w/$t; tar -C /src/$t -cf - . | tar -C /w/$t -xf -; cd /w/$t
 ./configure --no-ipv6 --tests --modulesdir=/w/$t/build/lib/unit/modules --modules=/w/$t/build/lib/unit/modules >/tmp/c$t 2>&1; ./configure python --config=python3-config >>/tmp/c$t 2>&1
 make -j2 all python3 tests >/tmp/m$t 2>&1 || { echo "$t BUILD FAILED"; grep -m5 -A4 error /tmp/m$t; return; }
 echo "$t warnings $(grep -c warning: /tmp/m$t)"; timeout 120 ./build/tests >/tmp/t$t 2>&1; echo "$t C tests rc=$?"; grep -E "alert" /tmp/t$t | grep -i fail | head -3; }
b m & b a & b b & wait
for t in m a b; do cd /w/$t; timeout 200 python3 -m pytest -q -p no:cacheprovider test/test_access_log.py test/test_status.py >/tmp/p$t 2>&1; echo "$t pytest $(tail -1 /tmp/p$t)"; grep ^FAILED /tmp/p$t | cut -c1-140; done
gcc -O2 -pthread -o /tmp/load /l/load.c; sleep infinity
