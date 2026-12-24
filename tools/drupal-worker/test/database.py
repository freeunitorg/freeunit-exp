#!/usr/bin/env python3
"""database.py CLASSIC_PORT WORKER_PORT: what a request leaves on its database connection must not reach the next request."""
import http.client,json,sys
def get(port,path):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=60);c.request('GET',path,headers={'Host':'127.0.0.1'});r=c.getresponse();b=r.read().decode()
    return r.status,b,r.getheader('X-Drupal-Worker') or ''
classic,worker=map(int,sys.argv[1:3]);bad=0
for k in ('begin','set','lock','temp'):
    out=[]
    for port in (classic,worker):
        s,b,x=get(port,'/leaktest/dbdirty?k='+k);assert (s,b)==(200,'dirty'),(port,k,s,b[:300])
        s,b,y=get(port,'/leaktest/dbstate');assert s==200,(port,k,s,b[:300])
        out.append(json.loads(b))
    diff={n:(v,out[1][n]) for n,v in out[0].items() if v!=out[1][n]};bad+=bool(diff)
    print('FAIL' if diff else 'ok  ',k,'same process' if x.split(':')[0]==y.split(':')[0] else 'new process',diff and f'classic, worker: {diff}' or '')
sys.exit(bool(bad))
