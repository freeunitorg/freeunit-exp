#!/bin/sh
# For tools/app.py, after build-deps.sh: the tree app/src (freeunit#1200 with
# the lab patch for applications), curl with HTTP/3 and unitd with PHP in ubapp/.
# apt: libnghttp2-dev, php-dev and libphp-embed of one version.
set -eu
L=$(cd "$(dirname "$0")" && pwd)
I=$L/inst
if [ ! -d "$L/app/src" ]; then
    git clone -q "${UNIT_GIT:-https://github.com/freeunitorg/freeunit}" "$L/app/src"
    git -C "$L/app/src" fetch -q origin pull/1200/head
    git -C "$L/app/src" checkout -q -b h3app 68193ffa
    git -C "$L/app/src" apply --index "$L/patches/unitd-h3app.patch"
fi
if [ ! -x "$L/bin/curl3" ]; then
    mkdir -p "$L/src/curl-dl"; cd "$L/src/curl-dl"
    curl -fsSLo curl.tar.xz https://curl.se/download/curl-8.17.0.tar.xz
    echo "955f6e729ad6b3566260e8fef68620e76ba3c31acf0a18524416a185acf77992  curl.tar.xz" | sha256sum -c -
    tar xf curl.tar.xz; cd curl-8.17.0
    ./configure --with-openssl="$I/ossl35" --with-ngtcp2="$I/ngtcp2-ossl35" --with-nghttp3="$I/nghttp3" \
        --disable-shared --without-libpsl --disable-ldap --without-brotli --without-zstd --without-libidn2 \
        --without-nghttp2 --without-libssh2 --disable-manual \
        LDFLAGS="-L$I/ossl35/lib" LIBS="-ldl -lpthread" >configure.log 2>&1
    make -j"${JOBS:-3}" >make.log 2>&1
    install -s src/curl "$L/bin/curl3"
fi
cd "$L"
SRC=$L/app/src UB=ubapp ./build-unit.sh ngtcp2 ossl35
SRC=$L/app/src UB=ubapp ASAN=1 ./build-unit.sh ngtcp2 ossl35
