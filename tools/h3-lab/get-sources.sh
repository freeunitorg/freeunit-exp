#!/bin/sh
# Fetches the libraries into src/, makes a test certificate and a FreeUnit
# tree with the lab patch in unit/.  UNIT_GIT and UNIT_REF select another tree;
# the patch was made on f4c3d9d.
set -eu
L=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$L/src" "$L/build" "$L/inst" "$L/bin"
get() { # TAG REPOSITORY DIR
    [ -d "$L/src/$3" ] || git clone -q --depth 1 -b "$1" --recurse-submodules \
        --shallow-submodules "https://github.com/$2" "$L/src/$3"
}
get openssl-3.5.10 openssl/openssl ossl35
get openssl-4.1.1  openssl/openssl ossl41
get v5.19.0        aws/aws-lc      aws-lc
get v1.27.0        ngtcp2/ngtcp2   ngtcp2
get v1.20.0        ngtcp2/nghttp3  nghttp3
get v1.72.0        nghttp2/nghttp2 nghttp2
[ -f "$L/lab/key.pem" ] || openssl req -x509 -newkey ec \
    -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 -subj /CN=localhost \
    -addext subjectAltName=DNS:localhost,IP:127.0.0.1 \
    -keyout "$L/lab/key.pem" -out "$L/lab/cert.pem" 2>/dev/null
if [ ! -d "$L/unit" ]; then
    git clone -q "${UNIT_GIT:-https://github.com/freeunitorg/freeunit}" "$L/unit"
    git -C "$L/unit" checkout -q -b h3lab "${UNIT_REF:-f4c3d9d}"
    git -C "$L/unit" apply --index "$L/patches/unitd-h3lab.patch"
fi
