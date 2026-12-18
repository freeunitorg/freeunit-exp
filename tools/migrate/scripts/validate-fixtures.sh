#!/bin/sh
# Convert each fixture pair and PUT the result to a throwaway unitd with
# scripts/validate.sh.  A third word on a line is a profile name.  The
# document root is replaced by ./scratch/www (it holds only a small
# index.php), listeners move to 127.0.0.1:18080+, and the access log goes
# to a temporary file.
#
#   scripts/run-unitd.sh start PATH/TO/unitd [MODULES_DIR]
#   scripts/validate-fixtures.sh
#
# Needs the PHP module in that unitd: without it each PUT answers 400 at
# /applications/NAME/type.  Exits with 0 when every PUT answers 200.
set -u

here=$(cd "$(dirname "$0")/.." && pwd)
www="$here/scratch/www"
out="$here/scratch/out"
mkdir -p "$www" "$out"
# An application with "script" does not start when the script file is
# missing: the PUT answers 500 and the log says "script realpath(...)
# failed".  So put a small index.php in the document root.
[ -f "$www/index.php" ] || printf '<?php\necho "ok\\n";\n' > "$www/index.php"
fx="$here/test/fixtures"
fail=0

for pair in \
    "bench/nginx.conf bench/php-fpm.conf" \
    "ddev/nginx-site-drupal11.conf ddev/www.conf" \
    "own/rules.conf own/rules-pool.conf" \
    "own/clean.conf own/clean-pool.conf" \
    "own/edge.conf own/edge-pool.conf" \
    "own/not-converted.conf own/not-converted-pool.conf" \
    "bench/nginx.conf bench/php-fpm.conf drupal" \
    "ddev/nginx-site-drupal11.conf ddev/www.conf drupal"
do
    set -- $pair
    name=$(echo "$1" | tr '/' '-' | sed 's/\.conf$//')
    profile=
    if [ $# -ge 3 ]; then
        name="$name-$3"
        profile="--profile $3"
    fi
    echo "== $1 + $2${profile:+ ($profile)}"
    # $profile is empty or two words; it is not quoted on purpose.
    node "$here/bin/nginx2freeunit.mjs" --nginx "$fx/$1" --fpm "$fx/$2" $profile \
        --root "$www" --out "$out/$name.json" --quiet 2> /dev/null
    echo "converter exit: $?"
    "$here/scripts/validate.sh" --test-ports 18080 --test-log "$out/$name.json" 2>&1
    rc=$?
    echo "validate exit: $rc"
    [ $rc -eq 0 ] || fail=1
done
exit $fail
