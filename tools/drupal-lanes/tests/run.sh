#!/bin/sh
#
# Creates a Drupal 9 site, upgrades it to 10, 11 and 12 in lanes and checks
# that every lane answers and keeps the content.  Needs what "lanes" needs,
# PHP 8.3 and 8.5, and access to packagist.org and packages.drupal.org.
#
#   tests/run.sh DIR    DIR must not exist; it is left for a look
#
# DB=mysql runs it on MariaDB or MySQL, as the user "lanes" with the password
# "lanes", who may create databases named lanes_%.  PORT sets another port.

set -eu

here=$(cd "$(dirname "$0")/.." && pwd)
dir=${1:?usage: tests/run.sh DIR}
lanes=$here/lanes
port=${PORT:-8080}
db=${DB:-sqlite}

mkdir "$dir"
dir=$(cd "$dir" && pwd)
cd "$dir"

stop() {
    rc=$?
    [ "$rc" -eq 0 ] || tail -n 40 .lanes/log/*.log .lanes/unit/unit.log 2>/dev/null || :
    "$lanes" down >/dev/null 2>&1 || :
    exit "$rc"
}

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
}

# The site: the project template of Drupal 9 with Drush.
composer create-project -q -n --no-install --ignore-platform-reqs \
    'drupal/recommended-project:^9.5' site
(
    cd site
    composer require -q -n --no-update 'drush/drush:^11'
    rm -f composer.lock
    printf '/vendor/\n/web/*\n/recipes/\n/.editorconfig\n/.gitattributes\n' > .gitignore
    git init -q
    git add .
    git -c user.name=test -c user.email=test@example.invalid commit -qm 'A site'
)

cp -R "$here/example/." .
sed -e "s/\"port\": 8080/\"port\": $port/" \
    -e "s/\"db\": \"sqlite\"/\"db\": \"$db\", \"mysql\": {\"username\": \"lanes\", \"password\": \"lanes\"}/" \
    "$here/example/lanes.json" > lanes.json
trap stop EXIT

"$lanes" init "$dir/site"
git -C repo.git config user.name test
git -C repo.git config user.email test@example.invalid
"$lanes" add d9
"$lanes" drush d9 site:install standard -y --site-name=Demo --account-pass=admin
"$lanes" drush d9 php:script "$here/tests/content.php"
"$lanes" drush d9 cache:rebuild

"$lanes" up
"$lanes" chain d10
"$lanes" reload
"$lanes" doctor
"$lanes" compare

# A lane that lacks an extension must stop before its update.
sed 's|"upgrade/9-10.php"||' lanes.json > lanes.new
mv lanes.json lanes.ok
mv lanes.new lanes.json
if out=$("$lanes" migrate d10 2>&1); then
    fail 'a lane without its "prepare" step was updated'
fi
case $out in
*ckeditor*) ;;
*) fail "wrong reason: $out" ;;
esac
"$lanes" status | grep '^d10 .*NOT MIGRATED' >/dev/null || fail 'd10 counts as migrated'

# The step can be repeated.
mv lanes.ok lanes.json
"$lanes" migrate d10
echo PASS
