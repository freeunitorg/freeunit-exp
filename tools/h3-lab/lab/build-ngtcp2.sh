#!/bin/sh
# bin/lab-ngtcp2-{ossl35,ossl41,awslc}; "build-ngtcp2.sh asan" adds -asan builds.
set -e
L=$(cd "$(dirname "$0")/.." && pwd)
cf="-O2 -g -Wall -Wextra"; sfx=
if [ "$1" = asan ]; then
    cf="-O1 -g -Wall -Wextra -fsanitize=address,undefined -fno-omit-frame-pointer"; sfx=-asan
fi
for t in ossl35 ossl41 awslc; do
    N=$L/inst/ngtcp2-$t; k=ossl; x=
    [ $t = awslc ] && k=boringssl && x=-lstdc++
    gcc $cf -I"$L/lab" -I"$L/inst/$t/include" -I"$N/include" -I"$L/inst/nghttp3/include" \
        -o "$L/bin/lab-ngtcp2-$t$sfx" "$L/lab/lab_ngtcp2.c" "$L/lab/lab_util.c" "$L/lab/lab_main.c" \
        "$L/inst/nghttp3/lib/libnghttp3.a" "$N/lib/libngtcp2_crypto_$k.a" "$N/lib/libngtcp2.a" \
        "$L/inst/$t/lib/libssl.a" "$L/inst/$t/lib/libcrypto.a" $x -ldl -lpthread
done
