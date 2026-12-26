#!/bin/sh
# life_all.sh <case> -- inside the container: one lifecycle case for master and each prototype mode.
C=$1
python3 /s/life_test.py master $C "master (sync)"
python3 /s/life_test.py proto  $C "proto sync" '{"write":"sync"}'
python3 /s/life_test.py proto  $C "proto async" '{"write":"async"}'
python3 /s/life_test.py proto  $C "proto async flush 0.2 s" '{"write":"async","flush_interval":0.2}'
python3 /s/life_test.py proto  $C "proto inline" '{"write":"inline"}'
python3 /s/life_test.py proto  $C "proto batch" '{"write":"batch"}'
