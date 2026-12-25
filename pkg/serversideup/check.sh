#!/bin/sh
#
# Build the "unit" variation of the Server Side Up PHP images with a given
# FreeUnit version and run their own image tests on it.  Nothing is published
# and nothing is written to their repository.
#
# Their current main is used.  While it has no "unit" variation, the patch
# next to this script is applied first.  The image is built on the official
# php:<version>-cli-<os> image; they compile the same base themselves.
#
# Usage: pkg/serversideup/check.sh <freeunit tag or branch> <php> <debian>
#   pkg/serversideup/check.sh 1.37.3 8.5 trixie
#
# Environment:
#   SSU_REPO    repository or local path to clone
#   SSU_REF     branch or tag of it (main)
#   BASE_IMAGE  base image, instead of php:<php>-cli-<debian>
#
# Needs git and docker.  Exit code: 0 passed, 1 build or test failed,
# 2 wrong usage, 3 the patch does not apply any more.

set -eu

if [ $# -ne 3 ]; then
    echo "usage: $0 <freeunit tag or branch> <php> <debian>" >&2
    exit 2
fi

freeunit=$1
php=$2
os=$3

here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/serversideup.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

git clone -q --depth 1 --branch "${SSU_REF:-main}" \
    "${SSU_REPO:-https://github.com/serversideup/docker-php.git}" "$tmp/src"
cd "$tmp/src"
echo "Server Side Up: $(git rev-parse HEAD)"

if [ -e src/variations/unit/Dockerfile ]; then
    echo "The unit variation comes from their repository."
elif git apply --index "$here/unit-variation.patch"; then
    echo "The unit variation comes from our patch."
else
    echo "$0: unit-variation.patch does not apply to their code any more" >&2
    exit 3
fi

# Every key of "dependencies" is a build argument.  FREEUNIT_VERSION is ours.
awk '
    /^dependencies:/ { on = 1; next }
    /^[^ #]/ { on = 0 }
    on && /^  [A-Z0-9_]+:/ {
        key = $1; sub(/:$/, "", key)
        value = $2; gsub(/"/, "", value)
        if (key != "FREEUNIT_VERSION") print key "=" value
    }' scripts/conf/php-versions-base-config.yml > "$tmp/args"

# A PHP version can build an extension from another source.
overrides=$(awk -v minor="$php" '
    /^      - minor:/ { gsub(/"/, "", $3); here = ($3 == minor); on = 0; next }
    /^[^ #]/ { here = 0; on = 0 }
    here && /^        php_extension_overrides:/ { on = 1; next }
    here && on && /^          - / { list = list sep $2; sep = " "; next }
    /^        [^ #]/ { on = 0 }
    END { print list }' scripts/conf/php-versions-base-config.yml)

set --
while IFS= read -r arg; do
    set -- "$@" --build-arg "$arg"
done < "$tmp/args"

if [ $# -eq 0 ]; then
    echo "$0: no versions found in their php-versions-base-config.yml" >&2
    exit 1
fi

image="serversideup/php:$php-unit-$os"

docker build "$@" \
    --build-arg FREEUNIT_VERSION="$freeunit" \
    --build-arg PHP_VERSION="$php" \
    --build-arg BASE_OS_VERSION="$os" \
    --build-arg PHP_EXTENSION_OVERRIDES="$overrides" \
    --build-arg BASE_IMAGE="${BASE_IMAGE:-php:$php-cli-$os}" \
    --file src/variations/unit/Dockerfile \
    --tag "$image" .

bash scripts/test-image.sh "$image"
