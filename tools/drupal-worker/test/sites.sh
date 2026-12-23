#!/bin/sh
# Inside a container with Drupal in /srv/pristine and this directory in /share:
# two fresh copies of the site, /srv/a (classic, port 8310) and /srv/b (the
# worker, port 8311).  AUDIT=1 turns StaticAudit.php on, PROCS=n sets the
# number of processes, RELOAD=custom turns the Reloader on.
S=${CONTROL:-/run/control.unit.sock}
T=$(dirname "$(readlink -f "$0")")
W=$(dirname "$T")

put() { curl -s -X PUT -d "$1" --unix-socket "$S" http://localhost/config; }

put '{"listeners":{},"applications":{}}' >/dev/null
sleep 1

for x in a b; do
    [ -d /srv/$x ] || cp -a /srv/pristine /srv/$x
    rm -rf /srv/$x/web/sites /srv/$x/web/modules
    cp -a /srv/pristine/web/sites /srv/$x/web/sites
    mkdir -p /srv/$x/web/modules
    cp -a "$T/leaktest" "$T/hotmod" /srv/$x/web/modules/
    # shellcheck disable=SC2016
    printf '%s\n' '$settings["trusted_host_patterns"]=["^127\\.0\\.0\\.1$","example$"];' \
        >> /srv/$x/web/sites/default/settings.php
    chown -R nobody /srv/$x/web/sites
    # The cached container has the old application root compiled in.
    db=/srv/$x/web/sites/default/files/.ht.sqlite
    for t in $(sqlite3 $db "select name from sqlite_master where type='table' and name like 'cache_%'"); do
        sqlite3 $db "delete from $t"
    done
    (cd /srv/$x/web && su -s /bin/sh nobody -c "php $T/prep.php")
done

rm -f /tmp/audit-b
env="\"DRUPAL_ROOT\":\"/srv/b/web\",\"DRUPAL_WORKER_DEBUG\":\"1\""
[ -n "$AUDIT" ] && env="$env,\"STATIC_AUDIT\":\"/tmp/audit-b\""
opt=
if [ -n "$RELOAD" ]; then
    env="$env,\"DRUPAL_WORKER_RELOAD\":\"$RELOAD\""
    opt=',"options":{"admin":{"opcache.revalidate_freq":"0","opcache.file_update_protection":"0"}}'
fi

rt() { echo "\"$1\":[{\"action\":{\"share\":\"/srv/$1/web\$uri\",\"types\":[\"!application/x-httpd-php\"],\"fallback\":{\"pass\":\"applications/$1\"}}}]"; }

put "{\"listeners\":{\"*:8310\":{\"pass\":\"routes/a\"},\"*:8311\":{\"pass\":\"routes/b\"}},
\"routes\":{$(rt a),$(rt b)},
\"applications\":{
\"a\":{\"type\":\"php\",\"root\":\"/srv/a/web\",\"script\":\"index.php\",\"processes\":${PROCS:-1},\"limits\":{\"timeout\":60}},
\"b\":{\"type\":\"php\",\"root\":\"$W\",\"script\":\"worker.php\",\"worker\":true,\"processes\":${PROCS:-1},\"limits\":{\"timeout\":60},\"environment\":{$env}$opt}}}"
