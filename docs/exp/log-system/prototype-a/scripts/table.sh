#!/bin/bash
# table.sh OUTFILE ROUNDS SECS "LOADS" MODE... : alternated rounds, the order rotates by one mode in each round
D=$(cd "$(dirname "$0")" && pwd); O=$1; N=$2; S=$3; L=$4; shift 4; M=("$@"); K=${#M[@]}
for r in $(seq 0 $((N-1))); do for l in $L; do
  R=(); for i in $(seq 0 $((K-1))); do R+=("${M[$(( (i + r * 3) % K ))]}"); done
  "$D/modes.sh" "$O" "$l" "$S" "${R[@]}" >/dev/null; done; done
