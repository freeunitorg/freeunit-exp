#!/bin/sh
# Builds bin/h2load (HTTP/1.1, h2, h3) from src/nghttp2, static against
# inst/awslc, inst/nghttp3, inst/ngtcp2-awslc.  src/ is not changed: the
# source is copied to build/nghttp2-src and patched there.
#
# apt: g++-14 (C++23 <print>; g++ 13 has none) libev-dev libc-ares-dev zlib1g-dev
#      autoconf automake libtool pkgconf
#
# autotools, not cmake: only configure.ac knows libngtcp2_crypto_boringssl.
set -e
L=$(cd "$(dirname "$0")" && pwd); I=$L/inst; W=$L/build/nghttp2-src
J=${J:-2}

for w in awslc nghttp3 ngtcp2-awslc; do
    until grep -q "^$w ok" $L/build-deps.log; do sleep 3; done
done

rm -rf $W; cp -a $L/src/nghttp2 $W; cd $W

# One fix: with -D and --warm-up-time stock h2load counts the bytes and
# datagrams of the warm-up in the result, so its MB/s is too high.
#
# With -D it prints "Lab: longest silence N ms": the connection that waited
# longest at the end.  Stock h2load does not show that a connection hangs.
#
# --no-udp-gso has no effect in stock 1.72.0; here it works.
#
# One other default: SO_RCVBUF of the QUIC sockets is 4 MB (the kernel cuts it
# to net.core.rmem_max), because the default 208 kB overflows in bulk runs.
#
# Lab knobs, by environment:
#   H2LOAD_RCVBUF=BYTES     another SO_RCVBUF; 0 = kernel default, as stock
#   H2LOAD_NO_GRO=1         do not set UDP_GRO on the client sockets
#   H2LOAD_IDLE_MS=N        max_idle_timeout transport parameter (0 = none;
#                           stock 30000)
#   H2LOAD_KEEPALIVE_MS=N   QUIC PING after N ms of silence (stock: never)
#   H2LOAD_RECONNECT=1      open a new connection after GOAWAY, when the last
#                           answer is there, and after a close; with -D only
patch -p1 < "$L/patches/h2load.patch"

autoreconf -i >autoreconf.log 2>&1
CC=gcc-14 CXX=g++-14 CFLAGS="-O3 -march=native" CXXFLAGS="-O3 -march=native" \
OPENSSL_CFLAGS="-I$I/awslc/include" \
OPENSSL_LIBS="$I/awslc/lib/libssl.a $I/awslc/lib/libcrypto.a -lpthread" \
LIBNGHTTP3_CFLAGS="-I$I/nghttp3/include" LIBNGHTTP3_LIBS="$I/nghttp3/lib/libnghttp3.a" \
LIBNGTCP2_CFLAGS="-I$I/ngtcp2-awslc/include" LIBNGTCP2_LIBS="$I/ngtcp2-awslc/lib/libngtcp2.a" \
LIBNGTCP2_CRYPTO_BORINGSSL_CFLAGS="-I$I/ngtcp2-awslc/include" \
LIBNGTCP2_CRYPTO_BORINGSSL_LIBS="$I/ngtcp2-awslc/lib/libngtcp2_crypto_boringssl.a" \
./configure --enable-app --enable-http3 --disable-shared --enable-static \
    --disable-examples --disable-hpack-tools --without-jemalloc \
    --without-libxml2 --without-systemd --without-mruby --without-neverbleed \
    >configure.out 2>&1
make -j$J -C third-party >make.log 2>&1
make -j$J -C lib >>make.log 2>&1
make -j$J -C src h2load >>make.log 2>&1
mkdir -p $L/bin; install -s src/h2load $L/bin/h2load
$L/bin/h2load --version
