#!/usr/bin/env python3
"""tab2.py <base mode> <files...>: as tab.py, but the paired column is against <base mode> (for example m-nolog)."""
import sys, re, statistics as st
from collections import defaultdict
base = sys.argv[1]
rows = []
for f in sys.argv[2:]:
    for line in open(f):
        if not line.startswith('mode='): continue
        d = dict(kv.split('=', 1) for kv in line.split() if '=' in kv and not kv.startswith('alog='))
        d['file'] = f; rows.append(d)
num = lambda x: float(x) if x not in (None, '-', '') else None
cells = defaultdict(list)
for d in rows:
    if d.get('dirty') == '1': continue
    cells[(d['load'], d['mode'], d['file'])].append(d)
loads = []; modes = []
for d in rows:
    if d['load'] not in loads: loads.append(d['load'])
    if d['mode'] not in modes: modes.append(d['mode'])
med = lambda v: st.median(v) if v else float('nan')
print("| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU of the log, ns/request (paired with %s) | Lost |" % base)
print("| --- | --- | --- | --- | --- | --- | --- |")
for L in loads:
    for m in modes:
        rps = []; cpu = []; lost = 0; dcpu = []
        for f in sorted(set(f for (l, mm, f) in cells if l == L and mm == m)):
            for d in cells[(L, m, f)]:
                rps.append(num(d['rps'])); cpu.append(num(d['cpu_ns/req'])); lost += num(d['lost']) or 0
                o = cells.get((L, base, f))
                if o and m != base: dcpu.append(num(d['cpu_ns/req']) - num(o[0]['cpu_ns/req']))
        if not rps: continue
        print("| %s | %s | %d | %d (%d to %d) | %d | %s | %d |" % (L, m, len(rps), med(rps), min(rps), max(rps), med(cpu),
              ("%+d (%+d to %+d)" % (med(dcpu), min(dcpu), max(dcpu))) if dcpu else "-", lost))
