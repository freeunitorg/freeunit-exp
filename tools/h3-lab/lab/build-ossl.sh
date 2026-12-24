#!/bin/sh
# bin/lab-ossl35 and bin/lab-ossl41.  "build-ossl.sh asan" adds an
# ASan+UBSan build with the suffix -asan (the libraries stay plain).
set -e
L=$(cd "$(dirname "$0")/.." && pwd)
cf="-O2 -g -Wall -Wextra"; sfx=
if [ "$1" = asan ]; then
    cf="-O1 -g -Wall -Wextra -fsanitize=address,undefined -fno-omit-frame-pointer"
    sfx=-asan
fi
mkdir -p "$L/bin"
for v in 35 41; do
    I=$L/inst/ossl$v
    if [ -f "$I/lib/libssl.a" ]; then
        libs="$I/lib/libssl.a $I/lib/libcrypto.a"
    else
        libs="-L$I/lib -Wl,-rpath,$I/lib -lssl -lcrypto"
    fi
    # shellcheck disable=SC2086
    gcc $cf -I"$L/lab" -I"$I/include" -I"$L/inst/nghttp3/include" \
        -o "$L/bin/lab-ossl$v$sfx" "$L/lab/lab_ossl.c" "$L/lab/lab_util.c" \
        "$L/lab/lab_main.c" "$L/inst/nghttp3/lib/libnghttp3.a" $libs \
        -ldl -lpthread
done
