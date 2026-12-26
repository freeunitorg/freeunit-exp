import json,os,re,socket,subprocess as sp,sys,time,signal
T='$request_line $status $body_bytes_sent "$header_referer" "$header_user_agent" [$time_local] $remote_addr'
O={"time":"$time_local","addr":"$remote_addr","line":"$request_line","status":"$status","bytes":"$body_bytes_sent","ref":"$header_referer","ua":"$header_user_agent"}
def ctl(m,p,b=b''):
    s=socket.socket(socket.AF_UNIX); s.settimeout(20); s.connect('/tmp/c.sock')
    s.sendall(b'%s %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n'%(m,p,len(b))+b); r=b''
    while 1:
        d=s.recv(65536)
        if not d: break
        r+=d
    return r.split(b'\r\n\r\n',1)[1]
MODES={'nolog':('m',None),'master':('m',{}),'A drop':('a',{}),'B drop':('b',{}),'A sync':('a',{'buffer':0}),'B sync':('b',{'write':'sync'}),'A wait':('a',{'overflow':'wait'}),'B wait':('b',{'on_full':'wait'})}
def cell(mode,th,fmt,secs=3):
    t,x=MODES[mode]; sp.run('rm -rf /tmp/st /tmp/access.log; mkdir -p /tmp/st',shell=True)
    c={"settings":{"listen_threads":th},"listeners":{"127.0.0.1:8080":{"pass":"routes"}},"routes":[{"action":{"return":200}}]}
    if x is not None: c["access_log"]=dict(path="/tmp/access.log",format=O if fmt=='json' else T,**x)
    u=sp.Popen([f'/w/{t}/build/sbin/unitd','--no-daemon','--user','root','--group','root','--control','unix:/tmp/c.sock','--statedir','/tmp/st','--log','/tmp/u.log','--pid','/tmp/u.pid'],stderr=sp.DEVNULL,stdout=sp.DEVNULL)
    for _ in range(100):
        try: ctl(b'GET',b'/config'); break
        except OSError: time.sleep(.05)
    r=ctl(b'PUT',b'/config',json.dumps(c).encode())
    if b'success' not in r: print(mode,r); u.kill(); return None
    rp=[int(p) for p in os.listdir('/proc') if p.isdigit() and b'unit: router' in open(f'/proc/{p}/cmdline','rb').read()][0]
    cpu=lambda: sum(map(int,open(f'/proc/{rp}/stat').read().rsplit(')',1)[1].split()[11:13]))
    c0=cpu(); o=sp.run(['/tmp/load','8080','3','40',str(secs)],capture_output=True,text=True).stdout; c1=cpu()
    rps,bad=map(int,re.findall(r'\d+',o)); time.sleep(.2)
    st=json.loads(ctl(b'GET',b'/status')); al=st.get('access_log') or {}; lost=al.get('lost',0); tot=st['requests']['total']
    u.send_signal(signal.SIGTERM); u.wait()
    n=int(sp.run("grep -vc '^#' /tmp/access.log",shell=True,capture_output=True,text=True).stdout or 0) if x is not None else 0
    return dict(mode=mode,th=th,fmt=fmt,rps=rps,bad=bad,ns=(c1-c0)*1e7/(rps*secs),lines=n,lost=lost,total=tot)
if __name__=='__main__':
    plan=[(m,1,'text') for m in ('nolog','master','A drop','B drop','A sync','B sync')]+[(m,4,'text') for m in ('nolog','master','A drop','B drop','A sync','B sync','A wait','B wait')]+[(m,4,'json') for m in ('master','A drop','B drop')]
    rounds=int(sys.argv[1]); f=open('/c/res.jsonl','a')
    for r in range(rounds):
        k=(r*5)%len(plan)
        for p in plan[k:]+plan[:k]:
            d=cell(*p)
            if d: f.write(json.dumps(d)+'\n'); f.flush()
