#!/bin/sh
# bin/lab-rust, bin/lab-wasm-hostcrypto, bin/lab-wasm-softcrypto.
#   build.sh [rust|wasm-hostcrypto|wasm-softcrypto]...   (default: all)
# Needs: rustup target add wasm32-wasip1, a C compiler, crates.io.
set -e
W=$(cd "$(dirname "$0")" && pwd)
L=$(dirname "$W")
J=${JOBS:-2}
cd "$W"
mkdir -p "$L/bin" out
[ $# -gt 0 ] || set -- rust wasm-hostcrypto wasm-softcrypto

lib() { # feature
    nice cargo build --locked -j "$J" --release -p labhost --features "$1" \
        --target-dir "target/$1"
}

bin() { # variant library [-DGUEST=...]
    v=$1; a=$2; shift 2
    gcc -c -DNAME="\"$v\"" "$@" -o "out/$v.o" host/blob.S
    gcc -O2 -g -Wall -Wextra -I"$L/lab" -o "$L/bin/.lab-$v" "$L/lab/lab_main.c" \
        "$L/lab/lab_util.c" "out/$v.o" "$a" -lpthread -ldl -lm -lgcc_s
    mv "$L/bin/.lab-$v" "$L/bin/lab-$v"         # an old one may be running
}

for v; do
    case $v in
    rust)
        lib native
        bin rust target/native/release/liblabhost.a
        ;;
    wasm-*)
        f=${v#wasm-}
        RUSTFLAGS="-C target-feature=+simd128 --cfg curve25519_dalek_bits=\"64\"" nice cargo build --locked \
            -j "$J" --release -p guest --features "$f" --target wasm32-wasip1 \
            --target-dir "target/guest-$f"
        cp "target/guest-$f/wasm32-wasip1/release/guest.wasm" "out/$f.wasm"
        lib wasm
        bin "$v" target/wasm/release/liblabhost.a -DGUEST="\"out/$f.wasm\""
        ;;
    *)
        echo "unknown variant: $v" >&2
        exit 2
        ;;
    esac
done
