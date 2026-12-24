#!/bin/sh
# build-unit.sh BACKEND TLS     fake|ngtcp2|ossl  ossl35|ossl41|awslc
# Builds unitd with one HTTP/3 backend in ub/BACKEND-TLS/ (or ub/...-asan/
# with ASAN=1).  The source is the working tree of unit/, without its build.
# A second run copies the changed files and builds again.
set -eu

L=$(cd "$(dirname "$0")" && pwd)
I=$L/inst

[ $# = 2 ] || { sed -n 2,5p "$0"; exit 2; }
be=$1 tls=$2

case $be in fake|ngtcp2|ossl) ;; *) echo "unknown backend $be" >&2; exit 2;; esac
case $tls in
    ossl35|ossl41) crypto=ossl ;;
    awslc)         crypto=boringssl ;;
    *) echo "unknown TLS library $tls" >&2; exit 2 ;;
esac
if [ "$be-$tls" = ossl-awslc ]; then
    echo "the OpenSSL QUIC server API is not in AWS-LC: skipped" >&2; exit 3
fi
[ -f "$L/lab/lab_$be.c" ] || { echo "no lab/lab_$be.c yet" >&2; exit 3; }

pair=$be-$tls
flags="-O2 -g -Wno-error=deprecated-declarations" asan=
# OpenSSL 4.1 deprecates ASN1_STRING_length(), which src/nxt_cert.c uses.
if [ "${ASAN:-0}" = 1 ]; then
    pair=$pair-asan
    asan=" -fsanitize=address -fno-omit-frame-pointer"
fi
T=$L/${UB:-ub}/$pair

mkdir -p "$T"
# Keeps the times, so make sees only real changes.
(cd "${SRC:-$L/unit}" && tar cf - --exclude=./.git --exclude=./build --exclude=./Makefile .) \
    | (cd "$T" && tar xf -)

mkdir -p "$T/h3lab"
inc="-I$L/lab -I$I/$tls/include"
libs=
if [ "$be" = ngtcp2 ]; then
    inc="$inc -I$I/ngtcp2-$tls/include"
    libs="$I/ngtcp2-$tls/lib/libngtcp2_crypto_$crypto.a $I/ngtcp2-$tls/lib/libngtcp2.a"
fi
if [ "$be" != fake ]; then
    inc="$inc -I$I/nghttp3/include"
    libs="$I/nghttp3/lib/libnghttp3.a $libs"
fi
for f in "lab_$be" lab_util; do
    # shellcheck disable=SC2086
    ${CC:-cc} $flags$asan -Wall -Wextra $inc -c "$L/lab/$f.c" -o "$T/h3lab/$f.o"
done

# Static TLS libraries for all pairs: AWS-LC is static, and so is the
# standalone host.  The directory has only the .a files, so -lssl finds them.
mkdir -p "$T/h3lab/lib"
ln -sf "$I/$tls/lib/libssl.a" "$I/$tls/lib/libcrypto.a" "$T/h3lab/lib/"

# AWS-LC needs the C++ library.
aux="-ldl -lpthread"
[ "$tls" = awslc ] && aux="-lstdc++ $aux"

export NXT_H3LAB_LIBS="h3lab/lab_$be.o h3lab/lab_util.o $libs"

cd "$T"
# Only when the configuration would differ: it rewrites build/.
key="${UB:-ub}|$flags$asan|$NXT_H3LAB_LIBS|$aux"
if [ ! -f Makefile ] || [ "$(cat h3lab/key 2>/dev/null)" != "$key" ] \
    || [ -n "$(find configure auto -newer h3lab/key 2>/dev/null)" ]
then
    # The tree with applications (UB=ubapp) also has HTTP/2, to compare.
    h2=
    [ "${UB:-ub}" = ub ] || h2=--h2
    # shellcheck disable=SC2086
    ./configure --openssl $h2 \
        --cc-opt="$flags$asan -DNXT_H3LAB=1 -I$L/lab -I$I/$tls/include" \
        --ld-opt="-L$T/h3lab/lib$asan -Wl,--push-state,--no-as-needed $aux -Wl,--pop-state" \
        >h3lab/configure.log 2>&1 \
        || { tail -5 h3lab/configure.log; tail -20 build/autoconf.err; exit 1; }
    printf %s "$key" >h3lab/key
fi

# make does not know the objects of the backend.
rm -f build/sbin/unitd
make -j"${JOBS:-3}" >h3lab/make.log 2>&1 \
    || { grep -E 'error|undefined' h3lab/make.log | head -20; exit 1; }

if [ "${UB:-ub}" != ub ]; then
    { [ -f build/php.done ] || { ./configure php && touch build/php.done; } && make php; } >h3lab/php.log 2>&1 \
        || { tail -5 h3lab/php.log; exit 1; }
fi

echo "$T/build/sbin/unitd"
