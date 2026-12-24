#!/bin/sh
# Builds bin/udprelay and bin/h1probe.
set -e
cd "$(dirname "$0")/.."; mkdir -p bin
for t in udprelay h1probe; do ${CC:-gcc} -O2 -Wall -Wextra -o bin/$t tools/$t.c; done
