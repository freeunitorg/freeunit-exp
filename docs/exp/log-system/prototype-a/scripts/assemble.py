#!/usr/bin/env python3
"""Fills report.tmpl.md with parts/*.md and the tables; writes report.md."""
import glob, os, re, subprocess
sh = lambda c: subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
P = {os.path.basename(f)[:-3]: open(f).read().strip() for f in glob.glob('parts/*.md')}
t = sh('python3 scripts/sum.py out/modes-text.jsonl').split('\n'); col = lambda l, ks: '|' + '|'.join(l.split('|')[k] for k in ks) + '|'
LN = {'ret1': 'static, 1 thread', 'ret4': 'static, 4 threads', 'ret8': 'static, 8 threads', 'app4': 'Python, 4 threads'}
def tab(ls, ks):
    o = [col(l, ks) for l in ls if l.startswith('|')]
    return '\n'.join(re.sub(r'\b(ret1|ret4|ret8|app4)\b', lambda m: LN[m.group(1)], l) for l in o)
P['MODES_TEXT'] = t[0].capitalize() + '.\n\n' + tab(t, (2, 3, 4, 5, 6, 7, 9, 10, 11))
j = sh('python3 scripts/sum.py out/modes-json.jsonl').split('\n')
P['MODES_JSON'] = j[0].capitalize() + '.\n\n' + tab(j, (1, 2, 3, 4, 5, 6, 9, 10, 11))
for k, a in (('VARIANTS', 'variants'), ('PROF', 'prof'), ('FLUSH', 'flush')):
    ls = sh('python3 scripts/sum2.py ' + a).split('\n'); P[k] = '\n'.join(l for l in ls if l.startswith('|'))
s = open('report.tmpl.md').read()
for _ in range(3): s = re.sub(r'@@(\w+)@@', lambda m: P.get(m.group(1), '@@MISSING ' + m.group(1) + '@@'), s)
open('report.md', 'w').write(s); print('missing:', re.findall(r'@@.*?@@', s), 'lines', s.count('\n'))
