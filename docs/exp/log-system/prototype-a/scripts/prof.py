#!/usr/bin/env python3
"""prof.py SECS CELL... (as bench.py; the binary must be a *-prof build, see instr.py).
ns for each record and phase; the cost of the probes, measured at the end by the same build, is taken off."""
import json, os, signal, sys, time
sys.path.insert(0, '/s')
from unitlib import *
PH = ['VALUE', 'ESCLEN', 'VALLOC', 'VCOPY', 'QUERY', 'SANIT', 'SETMEM', 'JLEN', 'JALLOC', 'JPRINT', 'ATTRS', 'OBJALLOC', 'LOCK', 'STATE', 'WRITE', 'UNLOCK', 'CTX', 'CALIB']
DEST = {"ext4": "/data/access.log", "shm": "/dev/shm/access.log", "null": "/dev/null"}
GHZ = float([l for l in open('/proc/cpuinfo') if 'MHz' in l][0].split(':')[1]) / 1000
for cell in sys.argv[2:]:
    label, binary, th, fmt, dest, req = cell.split(':')[:6]; th = int(th); path = DEST[dest]
    if os.path.exists('/tmp/alog.prof'): os.unlink('/tmp/alog.prof')
    p = start(binary, {}, '0' if th == 1 else ''); put(config(th, fmt, path)); time.sleep(.2)
    F = Foreign(); r = proc(); t0, _ = cpu(r)
    o = load(3, 40, sys.argv[1], req, 0, '1-3' if th == 1 else '').communicate()[0].split()
    t1, _ = cpu(r); fo = F.end(); time.sleep(.2); p.send_signal(signal.SIGQUIT); p.wait()
    if dest != 'null': os.unlink(path)
    rows = [l.split() for l in open('/tmp/alog.prof')]
    rec = sum(int(x[0]) for x in rows); by = sum(int(x[1]) for x in rows); c = {}; k = {}
    for x in rows:
        for i, v in enumerate(x[2:]):
            a, b = v.split(':'); c[PH[i]] = c.get(PH[i], 0) + int(a); k[PH[i]] = k.get(PH[i], 0) + int(b)
    cal = c['CALIB'] / k['CALIB']
    ns = {q: round((c[q] - k[q] * cal) / rec / GHZ, 1) for q in PH if q != 'CALIB' and k[q]}
    print(json.dumps(dict(cell=label, binary=binary, threads=th, fmt=fmt, dest=dest, req=req, rec=rec, foreign=fo, bytes_per_rec=round(by / rec), rps=round(int(o[0]) / float(o[2])),
          cpu_ns=round((t1 - t0) / int(o[0])), probe_ns=round(cal / GHZ, 1), probes=round(sum(k[q] for q in PH if q != 'CALIB') / rec, 1), ghz=GHZ, ns=ns, sum=round(sum(ns.values()), 1))), flush=True)
