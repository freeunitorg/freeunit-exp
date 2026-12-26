#!/bin/sh
# Cuts the ring functions out of the prototype and runs the stress test, also with ThreadSanitizer.
W=$(cd "$(dirname "$0")/.." && pwd)
flock WORK/measure.lock docker run --rm -v "$W/t/${1:-proto}/src:/src:ro" -v "$W/scripts:/s:ro" fu-alog-a sh -c '
python3 -I - <<P
s=open("/src/nxt_access_log_writer.c").read()
def f(a,b):
    i=s.index(a); return s[i:s.index(b,i)]
open("/tmp/ring_cut.c","w").write(f("u_char *\nnxt_access_log_ring_reserve(","nxt_int_t\nnxt_access_log_ring_wait(")+f("static size_t\nnxt_access_log_ring_chunk(","static nxt_access_log_result_t\nnxt_access_log_ring_drain("))
P
gcc -O2 -pthread -o /tmp/rt /s/ringtest.c && /tmp/rt; gcc -O1 -g -fsanitize=thread -DN=1500000UL -pthread -o /tmp/rts /s/ringtest.c; timeout 60 /tmp/rts 2>&1 | grep -E "WARNING|records|CORRUPT|#[0-2]" | head -20'
