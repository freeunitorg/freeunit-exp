#!/usr/bin/env python3
"""mem.py PORT N [STEP]: N mixed requests on one worker process; prints pid, memory (X-Drupal-Worker), statuses; then the median time for each kind."""
import http.client,re,sys,urllib.parse,time,statistics,collections
port=int(sys.argv[1]);N=int(sys.argv[2]);STEP=int(sys.argv[3]) if len(sys.argv)>3 else N//30
def rq(m,p,ck='',b=None,h={}):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=90);H={'Host':'127.0.0.1','User-Agent':'mem','Cookie':ck,**h};t=time.perf_counter();c.request(m,p,b,H);r=c.getresponse();d=r.read();return r,d.decode('utf8','replace'),(time.perf_counter()-t)*1e3
UE={'Content-Type':'application/x-www-form-urlencoded'}
def login(n):
    r,b,_=rq('GET','/en/user/login');f=re.search(r'name="form_build_id" value="([^"]+)"',b[b.index('user-login-form'):]).group(1)
    r,b,_=rq('POST','/en/user/login','',urllib.parse.urlencode({'name':n,'pass':n+'-pass','form_build_id':f,'form_id':'user_login_form','op':'Log in'}),UE)
    return [v.split(';')[0] for k,v in r.getheaders() if k.lower()=='set-cookie' and 'SESS' in v][-1]
A,L,B=login('admin'),login('alice'),login('bob')
def form(ck,path,name):
    r,b,_=rq('GET',path,ck);i=b.index('leaktest-form"');s=b[i:];g=lambda n:(re.search(rf'name="{n}" value="([^"]+)"',s) or [0,''])[1]
    return rq('POST',path,ck,urllib.parse.urlencode({'name':name,'form_build_id':g('form_build_id'),'form_token':g('form_token'),'form_id':'leaktest_form','op':'Go'}),UE)
mix=[('front cached','GET','/en',''),('front user','GET','/en',B),('uncached list','GET','/en/articles?r=%d',''),('node user','GET','/en/node/{n}',L),('edit','GET','/en/node/{n}/edit',A),('content','GET','/en/admin/content',A),('es node','GET','/es/node/{n}?r=%d',''),
 ('404','GET','/en/nope%d',''),('form error',None,'bad',B),('form ok',None,'good',L),('people','GET','/en/admin/people',A),('exception','GET','/en/leaktest/exception',''),('state','GET','/en/leaktest/state',B),('cron','GET','/en/leaktest/cron',A),('rss','GET','/en/leak-feed.xml?r=%d',''),('es edit','GET','/es/node/{n}/edit',A)]
st=collections.Counter();tm=collections.defaultdict(list);last=None;pids=[];curve=[]
for i in range(N):
    k,m,p,ck=mix[i%len(mix)]
    if m: r,b,t=rq(m,(p%i if '%d' in p else p).replace('{n}',str(1+i//len(mix)%18)),ck)
    else: r,b,t=form(ck,'/en/leaktest-form/plain',p)
    st[k,r.status]+=1;tm[k].append(t);x=r.getheader('X-Drupal-Worker')
    if x:
        pid,n,mb=x.split(':')
        if pid!=last: pids.append((i,pid)); last=pid
        if i%STEP<1: curve.append(f'{i}:{mb}')
print('port',port,'processes (at request, pid):',pids[:12],len(pids));print('MB:',' '.join(curve));print(dict(st))
print('median ms:',{k:round(statistics.median(v),1) for k,v in tm.items()})
