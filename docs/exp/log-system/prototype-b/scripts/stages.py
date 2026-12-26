#!/usr/bin/env python3
"""stages.py <files...>: medians of the stage timers (ns per record) from round.sh lines of the st-* modes.
One rdtsc costs 14.5 ns here (scripts/tsc.c).  A stage that is timed n times per record contains n * 14.5 ns
of timer cost; the column "net" subtracts it."""
import sys, re, statistics as st
from collections import defaultdict
RD = 14.5
names = {0: 'total of the handler', 1: 'context allocation', 2: 'text: render (nxt_tstr_query)', 3: 'json: render the members',
         4: 'json: UTF-8 check', 5: 'json: build the object', 6: 'json: length pass', 7: 'json: allocate the record',
         8: 'json: print pass', 9: 'mutex lock', 10: 'torn check and loss marker', 11: 'write()', 12: 'mutex unlock',
         13: 'text: variable lookup and handler', 14: 'text: escape scan', 15: 'text: allocate and copy',
         18: 'PR 196: two variables', 19: 'PR 196: timestamp', 20: 'PR 196: collect attributes', 21: 'PR 196: build the object',
         22: 'json: all of the building', 23: 'emit: sync record with write(), or copy into the ring'}
data = defaultdict(lambda: defaultdict(list)); calls = defaultdict(dict); extra = defaultdict(lambda: defaultdict(list))
for f in sys.argv[1:]:
    for line in open(f):
        if not (line.startswith('mode=st-') or line.startswith('mode=ps-')) or ' dirty=1 ' in line: continue
        mode = line.split()[0][5:]; load = line.split()[1][5:]
        for m in re.finditer(r' st(\d+)=(\d+)/(\d+)', line):
            i, ns, n = int(m.group(1)), float(m.group(2)), float(m.group(3))
            data[(mode, load)][i].append(ns); calls[(mode, load)][i] = n
        for k in ('rps', 'cpu_ns/req', 'csw/req'):
            m = re.search(r' %s=([0-9.]+)' % re.escape(k), line)
            extra[(mode, load)][k].append(float(m.group(1)))
for key in sorted(data):
    print("\n%s  %s   (n=%d runs, requests/s median %d)" % (key[0], key[1], len(data[key][0]), st.median(extra[key]['rps'])))
    print("| Stage | ns per record, median (min to max) | Timer pairs per record | Net ns |")
    print("| --- | --- | --- | --- |")
    for i in sorted(data[key]):
        v = data[key][i]; n = calls[key][i]
        print("| %d %s | %d (%d to %d) | %g | %d |" % (i, names.get(i, '?'), st.median(v), min(v), max(v), n, st.median(v) - RD * n))
