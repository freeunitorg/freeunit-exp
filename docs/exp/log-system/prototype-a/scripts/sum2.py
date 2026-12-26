#!/usr/bin/env python3
"""sum2.py variants|prof|flush|part|behave : the other tables of the report, from out/."""
import json, statistics as st, sys
def rows(f): return [json.loads(l) for l in open('out/' + f).read().replace('\0', '').split('\n') if l.strip().startswith('{')]
def med(v): return st.median(v)
def ok(r): return r.get('foreign', 0) <= 30
n = lambda v: '{:,}'.format(round(v))
rg = lambda v: '%s (%s to %s)' % (n(med(v)), n(min(v)), n(max(v)))
what = sys.argv[1]
if what == 'variants':
    R = [r for r in rows('variants.jsonl') if 'sum' not in r]; g = {}
    for r in R:
        if ok(r): g.setdefault((r['threads'], r['cell']), []).append(r['cpu_ns'])
    print('discarded', sum(not ok(r) for r in R), 'of', len(R)); T = (1, 4)
    print('| Cell | Runs | 1 thread, ns/request | above "off" | 4 threads, ns/request | above "off" |\n| --- | --- | --- | --- | --- | --- |')
    N = dict(off='no log', t1='text: render', t2='text: + lock', t3='text: + `write()` to /dev/null', t4='text: file on tmpfs', t5='text: file on ext4 (all)', o1='object: render', o2='object: + lock', o5='object: file on ext4 (all)', j1='PR 196: render', j2='PR 196: + lock', j5='PR 196: file on ext4 (all)')
    for k, v in N.items():
        a = [g[(t, k)] for t in T]; z = [med(g[(t, 'off')]) for t in T]
        print('| %s | %s | %s | %s | %s | %s |' % (v, '/'.join(str(len(x)) for x in a), rg(a[0]), n(med(a[0]) - z[0]) if k != 'off' else '-', rg(a[1]), n(med(a[1]) - z[1]) if k != 'off' else '-'))
if what == 'prof':
    g = {}
    for r in rows('variants.jsonl'):
        if 'sum' in r: g.setdefault(r['cell'], []).append(r)
    P = [('take the variables', ['VALUE', 'CTX', 'ATTRS']), ('template: prepare, allocate', ['QUERY', 'VALLOC']), ('escape: scan', ['ESCLEN']), ('copy into the string', ['VCOPY']), ('UTF-8 check', ['SANIT']), ('JSON object', ['OBJALLOC', 'SETMEM']), ('JSON length', ['JLEN', 'JALLOC']), ('JSON print with escape', ['JPRINT']), ('wait for the lock', ['LOCK']), ('repair, marker, unlock', ['STATE', 'UNLOCK']), ('`write()`', ['WRITE'])]
    c = ['text1', 'obj1', 'json1', 'text4', 'obj4', 'json4']
    print('| Phase | text, 1 thread | object, 1 | PR 196, 1 | text, 4 threads | object, 4 | PR 196, 4 |\n| --- | --- | --- | --- | --- | --- | --- |')
    val = lambda r, ks: sum(r['ns'].get(k, 0) for k in ks)
    for name, ks in P: print('| %s | %s |' % (name, ' | '.join(n(med([val(r, ks) for r in g[x]])) if any(val(r, ks) for r in g[x]) else '-' for x in c)))
    print('| **sum** | %s |' % ' | '.join('**' + n(med([r['sum'] for r in g[x]])) + '**' for x in c)); print('runs', [len(g[x]) for x in c], 'probe ns', med([r['probe_ns'] for x in c for r in g[x]]), 'probes per record', [med([r['probes'] for r in g[x]]) for x in c], 'sum range', [(min(r['sum'] for r in g[x]), max(r['sum'] for r in g[x])) for x in c])
if what in ('flush', 'part'):
    R = rows('flush.jsonl' if what == 'flush' else 'flush-part.jsonl'); g = {}; F = {}
    # "off" runs carry no format: the first of a pair belongs to text; both are the same cell
    for r in R:
        if ok(r): g.setdefault((r['threads'], r['fmt'], r['cell'].rstrip('2')) if what == 'flush' else (r['rps'] // 10 ** 4 if False else 0, '', r['cell']), []).append(r)
    print('discarded', sum(not ok(r) for r in R), 'of', len(R))
    if what == 'flush':
        print('| Threads | Format | Way | Runs | Requests/s | Router CPU, ns/request | above "off" | `write()` of the log for 1,000 records | p99.9, us |\n| --- | --- | --- | --- | --- | --- | --- | --- | --- |')
        for t in (1, 4):
            z = g[(t, 'off', 'off')]; zc = med([r['cpu_ns'] for r in z]); zw = med([r['writes_per_req'] for r in z])
            print('| %d | - | no log | %d | %s | %s | - | - | %s |' % (t, len(z), rg([r['rps'] for r in z]), rg([r['cpu_ns'] for r in z]), rg([r['p999'] for r in z])))
            for f in ('text', 'json'):
                for w, nm in (('ref', 'master' if f == 'text' else 'PR 196'), ('loop', 'loop'), ('timer', 'timer'), ('thread', 'thread')):
                    x = g.get((t, f, w))
                    if x: print('| %d | %s | %s | %d | %s | %s | %s | %s | %s |' % (t, f, nm, len(x), rg([r['rps'] for r in x]), rg([r['cpu_ns'] for r in x]), n(med([r['cpu_ns'] for r in x]) - zc), '%.1f' % ((med([r['writes_per_req'] for r in x]) - zw) * 1000), rg([r['p999'] for r in x])))
        for t in (1, 4):
            for f in ('text', 'json'): print('writer thread, % of one CPU:', t, f, [sorted(r['threads_pct'], reverse=True) for r in g.get((t, f, 'thread'), [])][:3], [round(r['bytes'] / r['n'] * r['rps'] / 1e6, 1) for r in g.get((t, f, 'thread'), [])][:3], 'MB/s')
    else:
        g = {}
        for r in R: g.setdefault(('low' if r['rps'] < 8000 else 'part', r['cell']), []).append(r) if ok(r) else 0
        for k in sorted(g): x = g[k]; print(k, len(x), 'rps', rg([r['rps'] for r in x]), 'cpu', rg([r['cpu_ns'] for r in x]), 'writes/1000', '%.1f' % (med([r['writes_per_req'] for r in x]) * 1000), 'p99', rg([r['p99'] for r in x]))
