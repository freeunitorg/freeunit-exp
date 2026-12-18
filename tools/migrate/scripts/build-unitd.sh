#!/bin/sh
# Build a throwaway unitd (and the PHP module, if the PHP embed library is
# installed) from a FreeUnit source tree.  The source is copied first, so the
# source tree is not changed.  Everything goes into ./scratch/ (git-ignored).
#
#   scripts/build-unitd.sh PATH/TO/freeunit
#
# Needs: a C compiler, make, libpcre2-dev.  For the PHP module also
# php-dev (php-config) and the PHP embed SAPI (libphpX.Y-embed on Debian
# and Ubuntu).
set -eu

src=${1:?usage: build-unitd.sh PATH/TO/freeunit}
here=$(cd "$(dirname "$0")/.." && pwd)
work="$here/scratch/build"

rm -rf "$work"
mkdir -p "$work"
# Copy the tree without .git; the build writes into the copy only.
# When the source is the freeunit-exp checkout that holds this tool, the
# copy goes into the tree itself.  So leave out ./tools/migrate/scratch,
# or the copy copies itself and does not stop.
(cd "$src" && tar --exclude=./.git --exclude=./tools/migrate/scratch -cf - .) |
    (cd "$work" && tar -xf -)

cd "$work"
./configure --no-ipv6 --modulesdir="$work/build/lib/unit/modules" > configure.log 2>&1
if command -v php-config > /dev/null 2>&1; then
    if ./configure php > configure-php.log 2>&1; then
        echo "PHP module: configured ($(php-config --version))"
    else
        echo "PHP module: not configured, see scratch/build/configure-php.log"
    fi
else
    echo "PHP module: php-config not found, building unitd only"
fi
make -j"$(nproc 2> /dev/null || echo 2)" > make.log 2>&1
echo "unitd: $work/build/sbin/unitd"
ls "$work/build/lib/unit/modules" 2> /dev/null || true
