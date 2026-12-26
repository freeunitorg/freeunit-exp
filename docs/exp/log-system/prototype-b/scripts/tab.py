#!/usr/bin/env python3
"""tab.py <files...>: medians of the decision table.

Reads the lines that round.sh prints.  A cell with dirty=1 (other processes used the CPUs) is left out.
For each load and mode: number of clean cells, median and range of requests/s, median router CPU per request
(all threads of the router process, the writer thread included), the cost against "off" of the same round
(paired, median of the per-round differences), p99, lost records, and the check written + lost - answers,
which is from 0 to the number of connections (requests in flight when the client stopped).
"""
import sys, re, statistics as st
from collections import defaultdict

rows = []
for f in sys.argv[1:]:
    for rnd, line in enumerate(open(f)):
        if not line.startswith('mode='): continue
        d = dict(kv.split('=', 1) for kv in line.split() if '=' in kv and not kv.startswith('alog='))
        d['file'] = f
        rows.append(d)

def num(x):
    try: return float(x)
    except: return None

cells = defaultdict(list)
for d in rows:
    if d.get('dirty') == '1': continue
    cells[(d['load'], d['mode'], d['file'])].append(d)

loads = []
for d in rows:
    if d['load'] not in loads: loads.append(d['load'])
modes = []
for d in rows:
    if d['mode'] not in modes: modes.append(d['mode'])

def med(v): return st.median(v) if v else float('nan')

print("| Load | Mode | n | Requests/s median (min to max) | Router CPU ns/request | CPU cost of the log, ns/request (paired with off) | Requests/s against off (paired) | p99 us | Lost | written+lost-answers |")
print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
for L in loads:
    for m in modes:
        rps = []; cpu = []; p99 = []; lost = 0; chk = []; dcpu = []; drps = []
        files = sorted(set(f for (l, mm, f) in cells if l == L and mm == m))
        for f in files:
            for d in cells[(L, m, f)]:
                rps.append(num(d['rps'])); cpu.append(num(d['cpu_ns/req'])); p99.append(num(d['p99']))
                lo = num(d['lost']) or 0; lost += lo
                wr = num(d['written']); ln = num(d['lines'])
                if wr is None and ln is not None: wr = ln          # master: lines of the file
                if wr is not None and m not in ('off', 'route-off'): chk.append(int(wr + lo - num(d['reqs'])))
                off = cells.get((L, 'off', f))
                if off and m != 'off':
                    o = off[0]
                    dcpu.append(num(d['cpu_ns/req']) - num(o['cpu_ns/req']))
                    drps.append(100.0 * (num(d['rps']) / num(o['rps']) - 1))
        if not rps: continue
        print("| %s | %s | %d | %d (%d to %d) | %d | %s | %s | %d | %d | %s |" % (
            L, m, len(rps), med(rps), min(rps), max(rps), med(cpu),
            ("%+d (%+d to %+d)" % (med(dcpu), min(dcpu), max(dcpu))) if dcpu else "-",
            ("%+.1f %% (%+.1f to %+.1f)" % (med(drps), min(drps), max(drps))) if drps else "-",
            med(p99), lost, ("%d to %d" % (min(chk), max(chk))) if chk else "-"))

# A/A: master-a against master-b of the same round
print()
print("A/A noise floor (master-a against master-b in the same round):")
for L in loads:
    dr = []; dc = []
    for f in sorted(set(f for (l, mm, f) in cells if l == L)):
        a = cells.get((L, 'master-a', f)); b = cells.get((L, 'master-b', f))
        if a and b:
            ra, rb = num(a[0]['rps']), num(b[0]['rps']); ca, cb = num(a[0]['cpu_ns/req']), num(b[0]['cpu_ns/req'])
            dr.append(abs(ra - rb) / ((ra + rb) / 2) * 100); dc.append(abs(ca - cb))
    if dr:
        print("  %s: n=%d  requests/s |a-b| median %.1f %%, max %.1f %%;  CPU ns/request |a-b| median %d, max %d" % (L, len(dr), med(dr), max(dr), med(dc), max(dc)))
