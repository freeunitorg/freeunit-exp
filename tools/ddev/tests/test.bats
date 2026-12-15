#!/usr/bin/env bats

# Tests for the FreeUnit DDEV add-on, in the layout of ddev/ddev-addon-template.
#
# Needs DDEV, Docker, bats-core, bats-assert, bats-file and bats-support.
# Run from tools/ddev:
#   bats ./tests/test.bats
# Skip the slow Drupal 12 test:
#   bats ./tests/test.bats --filter-tags '!drupal'

setup() {
  set -eu -o pipefail

  TEST_BREW_PREFIX="$(brew --prefix 2>/dev/null || true)"
  export BATS_LIB_PATH="${BATS_LIB_PATH:-}:${TEST_BREW_PREFIX}/lib:/usr/lib/bats"
  bats_load_library bats-assert
  bats_load_library bats-file
  bats_load_library bats-support

  export DIR="$(cd "$(dirname "${BATS_TEST_FILENAME}")/.." >/dev/null 2>&1 && pwd)"
  export PROJNAME="test-ddev-freeunit"
  mkdir -p "${HOME}/tmp"
  export TESTDIR="$(mktemp -d "${HOME}/tmp/${PROJNAME}.XXXXXX")"
  export DDEV_NONINTERACTIVE=true
  export DDEV_NO_INSTRUMENTATION=true
  export CI=true
  ddev delete -Oy "${PROJNAME}" >/dev/null 2>&1 || true
  cd "${TESTDIR}"
}

teardown() {
  set -eu -o pipefail
  ddev delete -Oy "${PROJNAME}" >/dev/null 2>&1
  if [ -n "${GITHUB_ENV:-}" ]; then
    [ -e "${GITHUB_ENV:-}" ] && echo "TESTDIR=${HOME}/tmp/${PROJNAME}" >> "${GITHUB_ENV}"
  else
    [ "${TESTDIR}" != "" ] && rm -rf "${TESTDIR}"
  fi
}

# GET a path from FreeUnit inside the web container; prints the body and
# then the status code on the last line.
fu_get() {
  ddev exec "curl -s -w '\n%{http_code}' http://127.0.0.1:8080$1"
}

@test "routes like Drupal's .htaccess, behind ddev-router" {
  set -eu -o pipefail
  cp -R "${DIR}/tests/testdata/web" "${TESTDIR}/web"
  run ddev config --project-name="${PROJNAME}" --project-type=php --docroot=web --php-version=8.5
  assert_success

  echo "# ddev add-on get ${DIR} in $(pwd)" >&3
  run ddev add-on get "${DIR}"
  assert_success
  run ddev restart -y
  assert_success

  run ddev freeunit version
  assert_success
  assert_output --partial "unit version:"

  # Through ddev-router (TLS ends there): FreeUnit runs index.php and sees
  # HTTPS from X-Forwarded-Proto.
  run curl -sfk "https://${PROJNAME}.ddev.site/node/1"
  assert_success
  assert_output --partial "server=Unit/"
  assert_output --partial "php=8.5"
  assert_output --partial "https=on"
  assert_output --partial "is_ddev_project=true"

  # PHP entry points
  run fu_get /index.php/node/2
  assert_line --index 0 --partial "server=Unit/"
  assert_output --partial "path_info=/node/2"
  run fu_get /update.php
  assert_output --partial "update.php ran"
  run fu_get /core/install.php
  assert_output --partial "install.php ran"

  # Static files come from the share
  run fu_get /sites/default/files/hello.txt
  assert_output --partial "served-static-file"
  assert_line --index -1 "200"

  # Denied: settings, YAML, Twig, dot files, vendor, other PHP files
  for path in /sites/default/settings.php /sites/default/services.yml \
      /core/themes/test/page.html.twig /sites/default/files/.htaccess \
      /vendor/autoload.txt /sites/default/files/evil.php; do
    run fu_get "${path}"
    assert_line --index -1 "404"
    refute_output --partial "secret"
    refute_output --partial "evil ran"
  done
}

@test "ddev xdebug toggles Xdebug for FreeUnit" {
  set -eu -o pipefail
  cp -R "${DIR}/tests/testdata/web" "${TESTDIR}/web"
  run ddev config --project-name="${PROJNAME}" --project-type=php --docroot=web
  assert_success
  run ddev add-on get "${DIR}"
  assert_success
  run ddev restart -y
  assert_success

  run fu_get /
  assert_output --partial "xdebug=off"

  run ddev xdebug on
  assert_success
  sleep 3
  run fu_get /
  assert_output --partial "xdebug=on"

  run ddev xdebug off
  assert_success
  sleep 3
  run fu_get /
  assert_output --partial "xdebug=off"
}

@test "ddev freeunit reload applies drupal.json and rejects a broken one" {
  set -eu -o pipefail
  cp -R "${DIR}/tests/testdata/web" "${TESTDIR}/web"
  run ddev config --project-name="${PROJNAME}" --project-type=php --docroot=web
  assert_success
  run ddev add-on get "${DIR}"
  assert_success
  run ddev restart -y
  assert_success

  run ddev freeunit reload
  assert_success
  assert_output --partial "Reconfiguration done"

  sed -i.bak 's/"max": 8/"max": "eight"/' .ddev/freeunit/drupal.json
  run ddev freeunit reload
  assert_failure
  assert_output --partial "Invalid configuration"
}

# bats test_tags=drupal
@test "Drupal 12 installer runs on FreeUnit" {
  set -eu -o pipefail
  run ddev config --project-name="${PROJNAME}" --project-type=drupal12 --docroot=web
  assert_success
  run ddev start -y
  assert_success
  run ddev composer create-project "drupal/recommended-project:^12" -n
  assert_success

  run ddev add-on get "${DIR}"
  assert_success
  run ddev restart -y
  assert_success

  run curl -sfkL "https://${PROJNAME}.ddev.site/core/install.php"
  assert_success
  assert_output --partial "Drupal"

  run fu_get /sites/default/settings.php
  assert_line --index -1 "404"
  run fu_get /core/core.services.yml
  assert_line --index -1 "404"
}
