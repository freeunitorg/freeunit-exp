#!/usr/bin/env python3
"""Memory of the router after a load with 4 threads: resident set, and the part of the rings that was touched."""
import signal, sys, time; sys.path.insert(0, '/s')
from unitlib import *
for b, f, k in (('proto', 'off', {}), ('proto', 'json', {'buffer': 0}), ('proto', 'json', {}), ('proto', 'json', {'buffer': 16 << 20}), ('pr196', 'json', {})):
    c = config(4, f, '/data/rss.log')
    if f != 'off': c['access_log'].update(k)
    p = start(b); put(c); r = proc(); o = load(3, 40, 2).communicate()[0].split()
    rss = [l.split()[1] for l in open('/proc/%d/status' % r) if l.startswith('VmRSS')][0]
    size = c['access_log'].get('buffer', 1 << 20) if f != 'off' and b == 'proto' else 0; t = []
    cur = None
    for l in open('/proc/%d/smaps' % r):
        a = l.split()
        if '-' in a[0] and len(a) > 4 and ':' not in a[0]: x, y = a[0].split('-'); cur = int(y, 16) - int(x, 16)
        elif a[0] == 'Rss:' and size and cur and size <= cur <= size + 8192: t.append(int(a[1]))
    print(json.dumps(dict(binary=b, fmt=f, **k, requests=int(o[0]), rss_kb=int(rss), rings_touched_kb=t)), flush=True); p.send_signal(signal.SIGQUIT); p.wait()
    if os.path.exists('/data/rss.log'): os.unlink('/data/rss.log')
