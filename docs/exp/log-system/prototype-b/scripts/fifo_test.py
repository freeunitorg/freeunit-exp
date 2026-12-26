#!/usr/bin/env python3
"""fifo_test.py <tree> <requests> <reader delay s> <name> [access_log members as JSON]

A reader of a FIFO that starts late.  The log path is a FIFO that a process holds open and does not read
for <reader delay> seconds; then it reads all.  A client sends <requests> requests on 4 connections.
Prints: answers before the reader started, answers in all, records that the reader got, the marker lines
and the sum of their counts, lost and written of /status, and the time of the last answer.
"""
import sys, os, time, json, threading, select
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ut

tree, n, delay, name = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
extra = json.loads(sys.argv[5]) if len(sys.argv) > 5 else {}
fifo = '/tmp/alog.fifo'
if os.path.exists(fifo): os.unlink(fifo)
os.mkfifo(fifo)
rfd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)        # holds the FIFO open, reads nothing yet

p = ut.start(tree)
al = {"path": fifo}; al.update(extra)
ut.conf(al if extra or tree != 'master' else fifo, threads=1)

got = bytearray(); done = threading.Event()
def reader():
    time.sleep(delay)
    idle = 0
    while idle < 15:                                   # 1.5 s without data ends the reader
        r, _, _ = select.select([rfd], [], [], 0.1)
        if r:
            try: got.extend(os.read(rfd, 1 << 20)); idle = 0
            except BlockingIOError: pass
        else: idle += 1
    done.set()
t0 = time.time()
threading.Thread(target=reader, daemon=True).start()
cl = [ut.Client(n=n // 4) for i in range(4)]
for c in cl: c.start()
deadline = t0 + delay + 12
while time.time() < deadline and any(c.is_alive() for c in cl): time.sleep(0.05)
for c in cl: c.stop = True
answers = sum(c.ok for c in cl)
alltimes = sorted(t for c in cl for t in c.times)
before = sum(1 for t in alltimes if t - t0 < delay)
last = (alltimes[-1] - t0) if alltimes else 0
done.wait(20)
st = ut.status()
open('/tmp/fifo.out', 'wb').write(bytes(got))
rec, mark, msum, bad = ut.lines('/tmp/fifo.out')
p.send_signal(15); p.wait()
print("%-34s requests=%d answers=%d answers_before_reader=%d last_answer_s=%.2f records_read=%d markers=%d marker_sum=%d bad_lines=%d status_lost=%s status_written=%s sum=%s" % (
    name, n, answers, before, last, rec, mark, msum, bad, st.get('lost'), st.get('written', '-'),
    (rec + st.get('lost', 0))))
