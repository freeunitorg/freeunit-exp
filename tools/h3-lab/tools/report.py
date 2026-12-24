#!/usr/bin/env python3
"""report.py [DIR]: the README tables from the rows in results/.

Each cell: median (minimum to maximum, number of runs).  A failed run (ok is
false) is never in a median; it is listed at the end.  Rows with warnings are
used, and the warnings are counted at the end.  Two variants differ only when
their ranges do not overlap.
"""
import collections
import json
import os
import statistics
import sys

D = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'results')
notes = collections.Counter()


def rows(name):
    with open(os.path.join(D, name + '.jsonl')) as f:
        return [json.loads(x) for x in f]


def cell(v, digits=1):
    if not v:
        return '-'
    return '%.*f (%.*f to %.*f, n=%d)' % (digits, statistics.median(v), digits, min(v),
                                          digits, max(v), len(v))


def table(title, cells, digits=1):
    cols = list(dict.fromkeys(c for _, c in cells))
    print('\n### %s\n\n| | %s |\n|%s' % (title, ' | '.join(cols), '---|' * (len(cols) + 1)))
    for r in dict.fromkeys(r for r, _ in cells):
        print('| %s | %s |' % (r, ' | '.join(cell(cells.get((r, c), []), digits) for c in cols)))


def bench(name, title, value, digits=1):
    cells = collections.OrderedDict()
    for d in rows(name):
        r, key = d['r'], (d['v'], d.get('size', 'value'))
        cells.setdefault(key, [])
        for w in r.get('warnings') or []:
            notes['warning, %s: %s' % (name, w)] += 1
        if r.get('ok'):
            cells[key].append(value(r))
        else:
            notes['FAILED, %s: %s, %s' % (name, *key)] += 1
    table(title, cells, digits)


def cpu(r):
    return r['server']['cpu_us_per_req']


bench('backends', 'Libraries: CPU us per request', cpu)
bench('backends', 'Libraries: requests per second', lambda r: r['req_s'], 0)
bench('handshakes', 'New connection with one request: CPU us', cpu, 0)
bench('hosts', 'unitd: CPU us per request, all threads of the router', cpu)
bench('tcp', 'HTTP/1.1 over TLS, static files: CPU us per request', cpu)
bench('extra', 'Single questions: CPU us per request', cpu)
bench('link', 'Behind a link: latency p50, ms', lambda r: r['lat_us']['p50'] / 1000)
bench('link', 'Behind a link: latency p99, ms', lambda r: r['lat_us']['p99'] / 1000)

for q in ('p50', 'p99'):
    cells = collections.OrderedDict()
    for d in rows('neighbours'):
        p = json.loads(d['probe'].splitlines()[0])
        cells.setdefault((d['size'], d['v']), []).append(p[q])
    table('HTTP/1.1 neighbour: latency %s, us' % q, cells, 0)

bench('workers_load', 'Router threads: requests per second', lambda r: r['req_s'], 0)
bench('workers_load', 'Router threads: CPU us per request', cpu)

for name, title in (('workers_rebind', 'client addresses change each second'),
                    ('workers_nobpf', 'the same without the BPF program'),
                    ('workers_grow', 'listen_threads goes from 1 to 2')):
    cells = collections.OrderedDict()
    for d in rows(name):
        for key, v in (('answered, %', 100 * d['r']['share']),
                       ('datagrams at the wrong thread', d['r']['foreign'])):
            cells.setdefault((d['v'], key), []).append(v)
    table('Router threads: ' + title, cells, 0)

for name, title in (('workers_shrink', 'listen_threads goes from 2 to 1'),
                    ('workers_again', 'listen_threads goes from 2 to 1 to 2')):
    cells = collections.OrderedDict()
    for d in rows(name):
        for key, v in (('old clients: answered, %', 100 * d['r']['old_share']),
                       ('new clients: served, %', 100 * d['r']['new_ok'] / d['r']['new']),
                       ('datagrams handed over', d['r']['handed'])):
            cells.setdefault((d['v'], key), []).append(v)
    table('Router threads: ' + title, cells, 0)

cells = collections.OrderedDict()
for d in rows('workers_leave'):
    r = d['r']
    lost = r.get('lost', 0) + r['failed']
    for key, v in (('answered', r['succeeded']), ('lost', lost), ('the thread is gone after, s', r['gone_s'])):
        cells.setdefault((d['load'] + ', ' + d['v'], key), []).append(v)
table('Router threads: one of two leaves', cells, 2)

bench('workers_detour', 'Router threads, 1 MB files: latency p99, ms', lambda r: r['lat_us']['p99'] / 1000)

for q in ('p50', 'p99'):
    cells = collections.OrderedDict()
    for d in rows('workers_h1'):
        cells.setdefault((d['v'], d['size']), []).append(d['probe']['raw_' + q])
    table('HTTP/1.1 neighbour, many HTTP/3 clients: latency %s, us' % q, cells, 0)
cells = collections.OrderedDict()
for d in rows('workers_h1'):
    if d['h3_req_s']:
        cells.setdefault((d['v'], d['size']), []).append(d['h3_req_s'])
table('The same runs: HTTP/3 requests per second', cells, 0)

bench('app', 'Through the router to PHP and files: requests per second', lambda r: r['req_s'], 0)
bench('app', 'The same runs: CPU us of the router per request', cpu)

cells = collections.OrderedDict()
for d in rows('memory'):
    for line in d['out'].splitlines():
        if line.startswith('DONE'):
            cells[d['v'], 'KB'] = [json.loads(line[5:])['pss_kb_per_conn']]
table('Memory per idle connection, 1000 connections', cells, 0)

print('\n### Notes\n')
for k, n in notes.items():
    print('- %d x %s' % (n, k))
