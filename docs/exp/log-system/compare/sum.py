import json,statistics as st,collections
d=collections.defaultdict(list)
for l in open('/c/res.jsonl'): r=json.loads(l); d[r['fmt'],r['th'],r['mode']].append(r)
for k,v in sorted(d.items()):
    q=[r['rps'] for r in v]; n=[r['ns'] for r in v]
    bad=[ (r['total'],r['lines'],r['lost']) for r in v if k[2]!='nolog' and r['total']!=r['lines']+r['lost']]
    print(*k,'| rps %d (%d-%d) | cpu ns %d (%d-%d) | lost %s | sum bad %s'%(st.median(q),min(q),max(q),st.median(n),min(n),max(n),[r['lost'] for r in v],bad))
