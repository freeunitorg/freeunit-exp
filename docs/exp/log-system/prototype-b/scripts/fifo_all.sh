#!/bin/sh
# fifo_all.sh [requests] [reader delay]  -- inside the container.  The late reader of a FIFO, all modes.
N=${1:-20000}; D=${2:-2}
python3 /s/fifo_test.py master $N $D "master (sync)"
python3 /s/fifo_test.py proto  $N $D "proto sync" '{"write":"sync"}'
python3 /s/fifo_test.py proto  $N $D "proto async-drop 64K" '{"write":"async"}'
ALOG_RE='^127\.0\.0\.1 GET / HTTP/1\.1 - - - - X{250}$' python3 /s/fifo_test.py proto  $N $D "proto async-drop 64K, records of 290 bytes" '{"write":"async","format":"$remote_addr $request_line $header_user_agent $header_user_agent $header_user_agent $header_user_agent XXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"}'
python3 /s/fifo_test.py proto  $N $D "proto async-drop 1M" '{"write":"async","buffer_size":1048576}'
python3 /s/fifo_test.py proto  $N $D "proto async-wait 64K" '{"write":"async","on_full":"wait"}'
python3 /s/fifo_test.py proto  $N $D "proto inline-drop 64K" '{"write":"inline"}'
python3 /s/fifo_test.py proto  $N $D "proto inline-wait 64K" '{"write":"inline","on_full":"wait"}'
python3 /s/fifo_test.py proto  $N $D "proto batch 64K" '{"write":"batch"}'
