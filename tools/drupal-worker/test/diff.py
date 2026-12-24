#!/usr/bin/env python3
"""Plays one scenario against the classic site (a, 8310) and a worker site, and compares status, headers and normalised bodies.
   python3 diff.py b|c|a [rounds]    (inside the container, after sites.sh with PREP=prep.php)
   "a" as the other side gives the noise floor (site a against itself would share state: copy sites first)."""
import functools,http.client,re,sys,urllib.parse,subprocess,difflib,json
X=sys.argv[1]; ROUNDS=int(sys.argv[2]) if len(sys.argv)>2 else 1
PORT={'a':8310,'b':8311,'c':8312,'d':8313}
SIDES=['a',X]; import os; NODIRTY=os.getenv('NODIRTY')
class Client:
    def __init__(s,side): s.side=side; s.ck={}
    def rq(s,m,p,b=None,h={}):
        H={'Host':'127.0.0.1','User-Agent':'diff','Accept':'text/html','Accept-Language':'en'}
        if s.ck: H['Cookie']='; '.join(f'{k}={v}' for k,v in s.ck.items())
        H.update({k:v for k,v in h.items() if v is not None})
        for t in range(2):
            try:
                c=http.client.HTTPConnection('127.0.0.1',PORT[s.side],timeout=90);c.request(m,p,b,H);r=c.getresponse();body=r.read();break
            except (http.client.RemoteDisconnected,ConnectionResetError) as e:
                return dict(status='closed '+type(e).__name__,h=[],body='',raw=b'')
        for k,v in r.getheaders():
            if k.lower()=='set-cookie':
                n,val=v.split(';')[0].split('=',1)
                if val=='deleted': s.ck.pop(n,None)
                else: s.ck[n]=val
        return dict(status=r.status,h=r.getheaders(),raw=body,body=body.decode('utf8','replace'))
def norm(t,side):
    t=re.sub(r'js-view-dom-id-[0-9a-f]+','DOMID',t).replace(f'/srv/{side}/','/srv/S/').replace(f':{PORT[side]}',':PORT')
    for a,b in [(r'(navigation-link-[\w-]*?|admin-toolbar__scroll-wrapper)-\d{5,10}\b',r'\1-RAND'),(r'data-drupal-selector="form-[\w-]+" type="hidden" name="form_build_id"','BUILDID'),(r'form-[A-Za-z0-9_-]{43}','form-BUILD'),(r'(form_token" value=")[^"]+',r'\1T'),(r'(token=)[A-Za-z0-9_-]{43}',r'\1T'),(r'js-view-dom-id-[0-9a-f]+','DOMID'),(r'view_dom_id":"[0-9a-f]+','VDOM'),(r'"views_dom_id:[0-9a-f]+"','"VDOM"'),
        (r'(SESS)[0-9a-f]{32}=[^;]+',r'\1'),(r'"[A-Za-z0-9_-]{43}"','"HASH"'),(r'(theme_token":")[^"]+',r'\1T'),(r'\b(\d\d):\d\d(:\d\d)?\b',r'\1:MM'),(r"\d+ (second|sec|minute|min|hour)s?( \d+ (second|sec|minute|min)s?)?( ago| hence)?","N AGO"),(r'\b17\d{8}\b','UNIXTIME'),(r'\b18\d{8}\b','UNIXTIME'),
        (r'--[A-Za-z0-9_-]{11}(?=["\s#])','--RND'),(r'data-history-node-id="\d+"','HIST'),(r'(contextual-token=")[^"]+',r'\1T'),(r'(data-drupal-ajax-container|data-dialog-id)="[^"]*"',''),(r'data-contextual-token="[^"]+"',''),(r'(callback=[^"]*?token=)[\w-]+',r'\1'),(r'(state:)[\w-]+',r'\1'),
        (r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[0-9a-f]{4}-[0-9a-f]{12}','UUID'),(r'\?t[a-z0-9]{5}"','?QUERY"'),(r'(cron/)[\w-]+',r'\1K'),(r'hash=[\w-]+','hash=H')]:
        t=re.sub(a,b,t)
    return t
SKIP={'date','x-drupal-worker','last-modified','etag','content-length','server','connection','transfer-encoding','expires','keep-alive'}
def hdr(r,side): return sorted(f'{k.lower()}: {norm(v,side)}' for k,v in r['h'] if k.lower() not in SKIP)
print=functools.partial(print,flush=True);bad=0
def cmp(name,ra,rb):
    global bad
    d=[]
    if ra['status']!=rb['status']: d.append(f"status {ra['status']} != {rb['status']}")
    ha,hb=hdr(ra,'a'),hdr(rb,X)
    d+=[f'- {x}' for x in ha if x not in hb]+[f'+ {x}' for x in hb if x not in ha]
    na,nb=norm(ra['body'],'a'),norm(rb['body'],X)
    if na!=nb: d+=[l[:220] for l in difflib.unified_diff(na.splitlines(),nb.splitlines(),lineterm='',n=0) if not l.startswith(('---','+++','@@'))][:14]
    bad+=bool(d); print(('DIFF ' if d else 'ok   ')+f"{name}  [{ra['status']} {len(ra['body'])}]")
    for l in d: print('      ',l)
C={(s,u):Client(s) for s in SIDES for u in ('anon','admin','alice','bob')}
def both(name,u,m,p,b=None,h={}):
    r=[C[s,u].rq(m,p(s) if callable(p) else p,b(s) if callable(b) else b,h(s) if callable(h) else h) for s in SIDES]; cmp(f'{name} <{u}> {m} {p if isinstance(p,str) else ""}',*r); return dict(zip(SIDES,r))
def fields(html,fid):
    """All default values of the form that holds form_id=fid."""
    for f in re.findall(r'<form.*?</form>',html,re.S):
        if f'value="{fid}"' in f:
            v=[]
            for t in re.findall(r'<input[^>]*>',f):
                a=dict(re.findall(r'([\w-]+)="([^"]*)"',t)); ty=a.get('type')
                if 'name' not in a or ty in('submit','file','image','button') or (ty in('checkbox','radio') and 'checked' not in a): continue
                v.append((a['name'],uh(a.get('value',''))))
            for n,x in re.findall(r'<textarea[^>]*name="([^"]+)"[^>]*>(.*?)</textarea>',f,re.S): v.append((n,uh(x)))
            for at,n,x in re.findall(r'<select([^>]*)name="([^"]+)"[^>]*>(.*?)</select>',f,re.S):
                o=re.search(r'<option value="([^"]*)" selected',x) or re.search(r'<option value="([^"]*)"',x)
                if o and 'multiple' not in at: v.append((n,uh(o.group(1))))
            return v
    raise SystemExit(f'form {fid} not found')
import html as _h; uh=_h.unescape
UE={'Content-Type':'application/x-www-form-urlencoded'}
def form(name,u,path,fid,change,op=None,extra_q='',h={},multipart=None):
    """GET the form, change values, POST it; both responses are compared."""
    g=both(name+' (form)',u,'GET',path)
    bodies={}
    for s in SIDES:
        try: v=[(k,x) for k,x in fields(g[s]['body'],fid) if k not in change]
        except SystemExit as e: print('DIFF  no form on side',s,g[s]['status']); globals()['bad']+=1; return g
        v+=list(change.items())+([('op',op)] if op else [])
        if multipart:
            B='----b0'; out=b''.join(f'--{B}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{x}\r\n'.encode() for k,x in v)
            n,fn,data=multipart; out+=f'--{B}\r\nContent-Disposition: form-data; name="{n}"; filename="{fn}"\r\nContent-Type: text/plain\r\n\r\n'.encode()+data+f'\r\n--{B}--\r\n'.encode(); bodies[s]=out
        else: bodies[s]=urllib.parse.urlencode(v)
    hh={'Content-Type':'multipart/form-data; boundary=----b0'} if multipart else UE
    return both(name+' (post)',u,'POST',path+extra_q,lambda s:bodies[s],{**hh,**h})
def follow(name,u,r):
    loc={s:next((v for k,v in r[s]['h'] if k.lower()=='location'),None) for s in SIDES}
    if not all(loc.values()): return
    return both(name+' (follow)',u,'GET',lambda s:re.sub(r'^https?://[^/]+','',loc[s]))
def login(u,pw=None): return follow('login','%s'%u,form('login',u,'/en/user/login','user_login_form',{'name':u,'pass':pw or (u+'-pass')},'Log in'))
def cli(*a):
    for s in SIDES:
        r=subprocess.run(['su','-s','/bin/sh','nobody','-c',f'cd /srv/{s}/web && php {os.path.dirname(os.path.abspath(__file__))}/ext.php '+' '.join(a)],capture_output=True,text=True); o=(r.stdout+r.stderr).strip()
        if 'done' not in o: print('CLI',s,o[:300])
def once(k):
    T=str(k)
    both('front','anon','GET','/en'); both('front es','anon','GET','/es')
    login('admin'); both('content','admin','GET','/en/admin/content')
    both('anon after admin','anon','GET','/en/recipes'); both('anon admin page 403','anon','GET','/en/admin/content')
    both('node','anon','GET','/en/node/1'); both('node','admin','GET','/en/node/1')
    login('alice'); login('bob')
    both('theme settings: people','admin','GET','/en/admin/people');
    for u in ('bob','alice','admin','anon'): both('state','%s'%u,'GET','/en/leaktest/state'); both('user page',u,'GET','/en/user')
    both('message set, not read','alice','GET','/en/leaktest/message'); both('other user sees no message','bob','GET','/en/leaktest/state'); both('anon sees no message','anon','GET','/en/leaktest/state'); both('owner sees the message','alice','GET','/en/leaktest/state')
    form('validation error','bob','/en/leaktest-form/plain','leaktest_form',{'name':'bad'},'Go')
    follow('next form is clean','alice',form('good form after a bad one','alice','/en/leaktest-form/plain','leaktest_form',{'name':'good'},'Go'))
    form('login error','anon','/en/user/login','user_login_form',{'name':'nobody','pass':'x'},'Log in')
    form('ajax','bob','/en/leaktest-form/plain','leaktest_form',{'pick':'b','_triggering_element_name':'pick','_drupal_ajax':'1'},None,'?ajax_form=1&_wrapper_format=drupal_ajax',{'X-Requested-With':'XMLHttpRequest'})
    both('ids after ajax','anon','GET','/en/articles?x='+T)
    follow('upload','alice',form('upload','alice','/en/leaktest-form/plain','leaktest_form',{'name':'up'},'Go',multipart=('files[file]',f'u{T}.txt',b'content')))
    both('edit','admin','GET','/en/node/2/edit'); both('admin page after an edit form','admin','GET','/en/admin/structure'); both('people after an edit form','admin','GET','/en/admin/people')
    follow('node edit','admin',form('node edit','admin','/en/node/11/edit','node_article_edit_form',{'title[0][value]':'Changed '+T},'Save'))
    both('anon sees the edit','anon','GET','/en/node/11')
    follow('preview','admin',form('preview','admin','/en/node/12/edit','node_article_edit_form',{'title[0][value]':'Preview '+T},'Preview'))
    both('anon does not see the preview','anon','GET','/en/node/12')
    both('es edit','admin','GET','/es/node/3/edit'); both('en edit after es','admin','GET','/en/node/3/edit')
    both('search','anon','GET','/en/search/node?keys=curry'+T); both('search es','anon','GET','/es/search/node?keys=curry')
    both('404','anon','GET','/en/nope'); both('404','admin','GET','/en/nope'); both('403','bob','GET','/en/admin/config'); both('405','anon','DELETE','/en/user/login'); both('OPTIONS','anon','OPTIONS','/en/node/1')
    both('exception','anon','GET','/en/leaktest/exception'); both('after exception','anon','GET','/en/leaktest/state')
    both('error','bob','GET','/en/leaktest/error'); both('after error','bob','GET','/en/leaktest/state')
    both('service ok','bob','GET','/en/leaktest/service'); both('service TypeError','bob','GET','/en/leaktest/service?broken=1'); both('service ok again','bob','GET','/en/leaktest/service')
    both('exit','anon','GET','/en/leaktest/exit'); both('after exit','anon','GET','/en/leaktest/state')
    both('cron','admin','GET','/en/leaktest/cron'); both('after cron','anon','GET','/en/leaktest/state')
    both('cron run by UI','admin','GET','/en/admin/config/system/cron')
    r=both('batch','admin','GET','/en/leaktest/batch')
    r=follow('batch','admin',r)
    if r:
        ids={s:re.search(r'id=(\d+)',r[s]['body']) for s in SIDES}
        if all(ids.values()):
            both('batch do','admin','POST',lambda s:f'/en/batch?id={ids[s].group(1)}&op=do&_format=json&_wrapper_format=drupal_ajax','',{**UE,'Accept':'application/json'})
            follow('batch end','admin',both('batch finished','admin','GET',lambda s:f'/en/batch?id={ids[s].group(1)}&op=finished'))
    both('state after batch','admin','GET','/en/leaktest/state')
    if not NODIRTY: both('dirty','alice','GET','/en/leaktest/dirty')
    both('after dirty','bob','GET','/en/leaktest/state'); both('after dirty','anon','GET','/en/leaktest/state')
    both('mail text','anon','GET','/en/leaktest/mail'); both('mail text again','anon','GET','/en/leaktest/mail')
    if not NODIRTY: both('open transaction','anon','GET','/en/leaktest/transaction'); both('after transaction','anon','GET','/en/leaktest/state')
    p=[re.search(r'/sites/default/files/styles/[^"\s?]+\?itok=[\w-]+',C[s,'anon'].rq('GET','/en/node/%d'%(3+k%6))['body']) for s in SIDES]
    if all(p):
        for s in SIDES: subprocess.run(['rm','-rf',f'/srv/{s}/web/sites/default/files/styles'])
        both('image style','anon','GET',lambda s:p[SIDES.index(s)].group(0)); both('image style bad token','anon','GET',lambda s:p[SIDES.index(s)].group(0).split('?')[0].replace('/styles/','/styles/x')+'?itok=bad')
    both('redirect','anon','GET','/en/leaktest/redirect'); both('redirect /','anon','GET','/user')
    both('other host name','anon','GET','/en/leaktest/state',None,{'Host':'other.example'}); both('first host again','anon','GET','/en/leaktest/state'); both('bad host','anon','GET','/en/leaktest/state',None,{'Host':'untrusted.test'}); both('bad host syntax','anon','GET','/en/leaktest/state',None,{'Host':'a b'}); both('no-JS bigpipe','bob','GET','/en/node/4')
    for s in SIDES: C[s,'bob'].ck['big_pipe_nojs']='1'
    both('bigpipe without JS','bob','GET','/en/node/5')
    for s in SIDES: C[s,'bob'].ck.pop('big_pipe_nojs',None)
    both('views filter','admin','GET','/en/admin/content?title=quiche&type=recipe&status=All&langcode=All'); both('views no filter','admin','GET','/en/admin/content')
    both('translate filter','admin','GET','/en/admin/config/regional/translate?string=Home&langcode=es&translation=all&customized=all'); both('translate no filter','admin','GET','/en/admin/config/regional/translate')
    both('translations','admin','GET','/en/node/1/translations'); both('es node form of en','admin','GET','/es/node/1/translations')
    for q in ('','?kw=quiche','','?kw=cake'): both('input required view','anon','GET','/en/leak-req'+q+(q and '&r=' or '?r=')+T)
    for i in range(3): both('view with a placeholder','anon','GET',f'/en/leak-long?r={T}{i}'); both('view with a placeholder and an argument','anon','GET',f'/en/leak-long2/{i+1}?r={T}{i}'); both('rss of fields','anon','GET',f'/en/leak-feed.xml?r={T}{i}')
    for i in range(2):
        for u in ('admin','alice'): both('own theme settings',u,'GET','/en/leaktest-form/plain'); both('own theme settings',u,'GET','/en/admin/content' )
    if not NODIRTY:
        for i in range(2): both('open transaction, write','anon','GET',f'/en/leaktest/txwrite?v={T}{i}'); both('is it committed?','anon','GET','/en/leaktest/txread')
    cli('name',f'Name{T}'); both('config changed outside','anon','GET','/en/articles'); both('config changed outside','bob','GET','/en/leaktest/state')
    both('route before install','admin','GET','/en/admin/structure/comment'); cli('install','comment'); both('module installed outside','admin','GET','/en/admin/structure/comment'); both('installed, node','anon','GET','/en/node/2'); both('modules page','admin','GET','/en/admin/modules')
    cli('uninstall','comment'); both('module uninstalled outside','admin','GET','/en/admin/structure/comment'); both('front after uninstall','anon','GET','/en')
    cli('cr'); both('cache rebuild outside','anon','GET','/en/recipes'); both('cache rebuild outside','admin','GET','/en/admin/content')
    cli('tz','America/Lima'); both('time zone changed outside','anon','GET','/en/leaktest/state'); cli('tz','UTC')
    follow('module install by UI','admin',form('module install by UI','admin','/en/admin/modules','system_modules',{'modules[comment][enable]':'1'},'Install')); both('comment','admin','GET','/en/admin/structure/comment'); cli('uninstall','comment')
    for u in ('alice','bob','admin'): follow('logout',u,form('logout',u,'/en/user/logout/confirm','user_logout_confirm',{},'Log out')); both('after logout',u,'GET','/en/leaktest/state')
for k in range(1,ROUNDS+1):
    print('=== round',k); once(k)
for s in SIDES:
    print('rows',s,subprocess.run(['sqlite3',f'/srv/{s}/web/sites/default/files/.ht.sqlite',"select (select count(*) from cache_data where cid like '%:results:%'),(select count(*) from cache_page),(select count(*) from cache_render),(select count(*) from semaphore)"],capture_output=True,text=True).stdout.strip(),'(view results | page | render | locks)')
print('TOTAL differences:',bad)
