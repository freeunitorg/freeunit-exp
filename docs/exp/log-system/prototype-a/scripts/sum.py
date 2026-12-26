#!/usr/bin/env python3
"""sum.py FILE [FMT] : median (min to max) of each cell of the mode table."""
import json, statistics as st, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.startswith('{')]; g = {}
for r in rows:
    if len(sys.argv) > 2 and r['fmt'] != sys.argv[2]: continue
    if r.get('foreign', 0) > 30: skip = globals().get('skip', 0) + 1; continue
    g.setdefault((r['fmt'], r['load'], r['mode']), []).append(r)
o = ['off', 'master-off', 'route-off', 'sync', 'async-drop', 'async-wait', 'master', 'master-b', 'pr196', 'pr196-b']
f = lambda x, k: '%s (%s to %s)' % tuple('{:,}'.format(round(v)) for v in (st.median([i[k] for i in x]), min(i[k] for i in x), max(i[k] for i in x)))
print('discarded (foreign CPU over 30 % of one CPU):', globals().get('skip', 0), 'of', len(rows)); print('| Format | Load | Mode | Runs | Requests/s | Router CPU, ns/request | p99, us | p99.9, us | Written | Dropped | Sum exact |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |')
for k in sorted(g, key=lambda k: (k[0], ['ret1', 'ret4', 'ret8', 'app4'].index(k[1]), o.index(k[2]))):
    x = g[k]
    print('| %s | %s | %s | %d | %s | %s | %s | %s | %s | %s | %s |' % (*k, len(x), f(x, 'rps'), f(x, 'cpu_ns'), f(x, 'p99'), f(x, 'p999'), '{:,}'.format(sum(i['written'] for i in x)), '{:,}'.format(sum(i['dropped'] for i in x)), 'yes' if all(i['exact'] and not i['bad'] for i in x) else 'NO'))
