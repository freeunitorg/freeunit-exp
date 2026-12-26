#!/usr/bin/env python3
"""One round of measurements, in the container.
bench.py SECS CELL...   CELL = label:binary:threads:format:dest:request[:env=val,...[:usleep]]
 format: off | text | object | json    dest: ext4 | shm | null    request: min | real
Prints one JSON line for each cell. Router CPU = run time of all threads of the router (schedstat).
With 1 router thread the server is on CPU 0 and the client on CPU 1-3; otherwise nothing is pinned."""
import json, os, signal, subprocess, sys, time
sys.path.insert(0, '/s')
from unitlib import *
DEST = {"ext4": "/data/access.log", "shm": "/dev/shm/access.log", "null": "/dev/null"}
def writes(r): return int(dict(l.split(': ') for l in open('/proc/%d/io' % r).read().splitlines())['syscw'])
def threads(r): return {t: int(open('/proc/%d/task/%s/schedstat' % (r, t)).read().split()[0]) for t in os.listdir('/proc/%d/task' % r)}
secs = sys.argv[1]
for cell in sys.argv[2:]:
    f = cell.split(':'); label, binary, th, fmt, dest, req = f[:6]
    env = dict(x.split('=') for x in f[6].split(',')) if len(f) > 6 and f[6] else {}
    pause = f[7] if len(f) > 7 else '0'
    th = int(th); path = DEST[dest]
    p = start(binary, env, '0' if th == 1 else '')
    put(config(th, fmt, path)); time.sleep(.2)
    F = Foreign(); r = proc(); t0, s0 = cpu(r); w0 = writes(r); h0 = threads(r)
    o = load(3, 40, secs, req, pause, '1-3' if th == 1 else '').communicate()[0].split()
    t1, s1 = cpu(r); w1 = writes(r); h1 = threads(r); fo = F.end()
    n, bad, d = int(o[0]), int(o[1]), float(o[2])
    time.sleep(.2); p.send_signal(signal.SIGQUIT); p.wait()
    lines = size = None
    if fmt != 'off' and dest != 'null':
        lines = int(subprocess.run(['wc', '-l', path], capture_output=True, text=True).stdout.split()[0])
        size = os.path.getsize(path); os.unlink(path)
    try: err = [l.strip()[20:] for l in open('/tmp/u.log') if '[alert]' in l or '[warn]' in l][:3]
    except OSError: err = []
    print(json.dumps(dict(cell=label, binary=binary, threads=th, fmt=fmt, dest=dest, req=req, env=env, rps=round(n / d), n=n, bad=bad,
          cpu_ns=round((t1 - t0) / n), foreign=fo, writes_per_req=round((w1 - w0) / n, 4), threads_pct=sorted((round((h1[k] - h0.get(k, 0)) / d / 1e7, 1) for k in h1), reverse=True), sw_per_kreq=round((s1 - s0) * 1000 / n, 2), lines=lines, bytes=size,
          p50=float(o[3]), p99=float(o[4]), p999=float(o[5]), max=float(o[6]), err=err)), flush=True)
