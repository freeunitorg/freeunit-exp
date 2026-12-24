#!/bin/sh
# Makes the applications for test/server.py: Symfony, Laravel, CodeIgniter with
# routes that change the state of the process or of a database connection.
# Needs Composer and the network.
#
#   sh test/apps.sh <empty directory>

set -eu

dir=${1:?"usage: apps.sh <empty directory>"}
tool=$(cd "$(dirname "$0")/.." && pwd)
mkdir -p "$dir"
cd "$dir"

add_worker() {
    composer config repositories.php-worker "{\"type\": \"path\", \
\"url\": \"$tool\", \"options\": {\"symlink\": false}}"
    composer require -q --no-interaction 'freeunit/php-worker:@dev'
    vendor/bin/fu-worker init . --classic
}

composer create-project -q --no-interaction symfony/skeleton:'^7.4' symfony
(
    cd symfony
    composer require -q --no-interaction symfony/runtime:'^7.4' \
        symfony/twig-bundle symfony/orm-pack
    cp -R "$tool/test/apps/symfony/." "$tool/test/apps/database.php" .
    # .env would win over the "environment" of the server in classic mode.
    sed '/^DATABASE_URL=/d' .env > .env.new
    mv .env.new .env
    printf 'APP_ENV=prod\nAPP_DEBUG=0\n' > .env.local
    add_worker
    php bin/console cache:clear -q
)

composer create-project -q --no-interaction laravel/laravel laravel
(
    cd laravel
    cat "$tool/test/apps/laravel/routes.php" >> routes/web.php
    cp "$tool/test/apps/database.php" .
    sed -e 's/^APP_DEBUG=.*/APP_DEBUG=false/' \
        -e 's/^APP_ENV=.*/APP_ENV=production/' \
        -e 's/^SESSION_DRIVER=.*/SESSION_DRIVER=file/' .env > .env.new
    mv .env.new .env
    composer require -q --no-interaction laravel/octane
    add_worker
)

composer create-project -q --no-interaction codeigniter4/appstarter codeigniter
(
    cd codeigniter
    cp -R "$tool/test/apps/codeigniter/." "$tool/test/apps/database.php" .
    printf 'CI_ENVIRONMENT = production\napp.baseURL = "http://localhost/"\n' > .env
    php spark worker:install
    add_worker
)
