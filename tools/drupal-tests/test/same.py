#!/usr/bin/env python3
"""same.py BASE.xml OTHER.xml : compares outcome and number of assertions of each test. Exit 1 on a difference."""
import sys,xml.etree.ElementTree as E
def load(f):
    d={}
    for c in E.parse(f).iter('testcase'):
        o=[x.tag+':'+(x.get('type') or '') for x in c if x.tag in('failure','error','skipped','warning')]
        d[c.get('class')+'::'+c.get('name')]=(tuple(o) or ('pass',),c.get('assertions'))
    return d
a,b=load(sys.argv[1]),load(sys.argv[2]); bad=[k for k in sorted(set(a)|set(b)) if a.get(k)!=b.get(k)]
for k in bad: print('DIFF',k,a.get(k),b.get(k))
n={}
for v in a.values(): n[v[0][0].split(':')[0]]=n.get(v[0][0].split(':')[0],0)+1
print(f"{len(a)} tests, {len(bad)} differences; baseline outcomes {n}"); sys.exit(bool(bad))
