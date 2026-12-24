#!/bin/sh
# Builds bin/udprelay, bin/h1probe, bin/nobpf and a static bin/bpfcheck.
set -e
cd "$(dirname "$0")/.."; mkdir -p bin
for t in udprelay h1probe nobpf; do ${CC:-gcc} -O2 -Wall -Wextra -o bin/$t tools/$t.c; done
${CC:-gcc} -O2 -Wall -Wextra -static -o bin/bpfcheck tools/bpfcheck.c
