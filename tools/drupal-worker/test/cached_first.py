#!/usr/bin/env python3
"""cached_first.py PORT PATH: a process whose first request is a hit of the page cache must stay.  Restart the application after PATH is in the cache."""
import http.client,sys
pids=set();first=None
for _ in range(10):
    c=http.client.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=60);c.request('GET',sys.argv[2],headers={'Host':'127.0.0.1'});r=c.getresponse();r.read()
    assert (r.status,r.getheader('X-Drupal-Cache'))==(200,'HIT'),(r.status,r.getheaders())
    pid,n,_=r.getheader('X-Drupal-Worker').split(':');first=first or n;pids.add(pid)
assert first=='1','this process has served requests before, restart the application'
print('ok' if len(pids)==1 else 'FAIL','10 requests,',len(pids),'processes');sys.exit(len(pids)!=1)
