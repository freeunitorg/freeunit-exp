#!/usr/bin/env python3
"""mkreport.py: put the measured tables into the text.  out/part[1-5].md + out/table/*.txt -> report.md"""
import subprocess, glob, os
W = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
def run(*a): return subprocess.check_output(a).decode()
names = {'ret:1': 'static, 1 thread', 'ret:4': 'static, 4 threads', 'ret:8': 'static, 8 threads', 'app:4': 'Python, 4 threads'}
mn = {'off': 'off', 'route-off': 'route off', 'sync': 'sync', 'async-drop': 'async, drop', 'async-wait': 'async, wait', 'batch': 'batch',
      'master-a': 'master with the log, a', 'master-b': 'master with the log, b',
      'm-nolog': 'master, no log', 'm-text': 'master, text', 'm-obj': 'master, object format', 'pr196': 'PR 196, `"format": "json"`',
      'p-obj-c': 'object format, compiled, sync', 'p-sem-c': 'PR 196 record, compiled, sync',
      'p-obj-ca': 'object format, compiled, async', 'p-sem-ca': 'PR 196 record, compiled, async',
      'v3-async': 'version 3, ring 64 KiB', 'v3-async2': 'version 3, ring 64 KiB, second cell', 'async-drop2': 'final, ring 64 KiB, second cell',
      'async-256k': 'final, ring 256 KiB', 'async-1m': 'final, ring 1 MiB'}
def nice(text, keep=None, rename=None):
    out = []
    for l in text.splitlines():
        if not l.startswith('|'):
            if l.strip(): out.append(l)
            continue
        c = [x.strip() for x in l.strip('|').split('|')]
        if c[0] in names:
            if keep and c[1] not in keep: continue
            c[0] = names[c[0]]; c[1] = (rename or mn).get(c[1], mn.get(c[1], c[1]))
        out.append('| ' + ' | '.join(c) + ' |')
    return '\n'.join(out)
AA = 'A/A noise floor (master-a against master-b in the same round):'
pooled = run('python3', W+'/scripts/tab.py', *sorted(glob.glob(W+'/out/table/[tuvw]-*.txt')))
stable = nice(pooled, keep=('off', 'route-off', 'sync', 'batch', 'master-a', 'master-b'))
stable = stable.replace(AA, '\nA/A noise floor, master with the log against itself in the same round:\n\n```') + '\n```'
asyn = nice(run('python3', W+'/scripts/tab.py', *sorted(glob.glob(W+'/out/table/w-*.txt'))))
asyn = asyn.replace(AA, '\nA/A noise floor of these 3 rounds:\n\n```') + '\n```'
drop = nice(run('python3', W+'/scripts/tab2.py', 'sync', *sorted(glob.glob(W+'/out/table/d-*.txt'))), rename={'async-drop': 'final, ring 64 KiB'})
rend = nice(run('python3', W+'/scripts/tab2.py', 'm-nolog', *sorted(glob.glob(W+'/out/table/r-*.txt'))))
body = ''.join(open(W+'/out/part%d.md' % i).read() for i in (1, 2, 3, 4, 5))
for k, v in (('STABLE_TABLE', stable), ('ASYNC_TABLE', asyn), ('DROP_TABLE', drop), ('RENDER_TABLE', rend)):
    assert body.count(k) == 1, k
    body = body.replace(k, v)
open(W+'/report.md', 'w').write(body)
print(len(body.splitlines()), 'lines')
