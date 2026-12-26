import sys; sys.path.insert(0,'/c')
from bench import *
import threading
def start(mode,path):
    t,x=MODES[mode]; sp.run('rm -rf /tmp/st; mkdir -p /tmp/st',shell=True)
    c={"settings":{"listen_threads":4},"listeners":{"127.0.0.1:8080":{"pass":"routes"}},"routes":[{"action":{"return":200}}],"access_log":dict(path=path,format=T,**x)}
    u=sp.Popen([f'/w/{t}/build/sbin/unitd','--no-daemon','--user','root','--group','root','--control','unix:/tmp/c.sock','--statedir','/tmp/st','--log','/tmp/u.log','--pid','/tmp/u.pid'],stderr=sp.DEVNULL,stdout=sp.DEVNULL,start_new_session=True)
    for _ in range(100):
        try: ctl(b'GET',b'/config'); break
        except OSError: time.sleep(.05)
    assert b'success' in ctl(b'PUT',b'/config',json.dumps(c).encode()); return u
def lost(): return (json.loads(ctl(b'GET',b'/status')).get('access_log') or {}).get('lost')
def total(): return json.loads(ctl(b'GET',b'/status'))['requests']['total']
def req(n):
    s=socket.create_connection(('127.0.0.1',8080)); s.settimeout(15); ok=0
    for i in range(n):
        s.sendall(b'GET /%d HTTP/1.1\r\nHost: a\r\n\r\n'%i); r=b''
        try:
            while b'\r\n\r\n' not in r: 
                d=s.recv(4096)
                if not d: return ok
                r+=d
        except OSError: return ok
        ok+=1
    return ok
for m in ('master','A drop','B drop','A wait','B wait'):
    # reader 2 s late, 20000 requests
    p='/tmp/ff'; sp.run('rm -f '+p,shell=True); os.mkfifo(p); fd=os.open(p,os.O_RDONLY|os.O_NONBLOCK); u=start(m,p); got=bytearray(); stop=[0]
    def rd():
        time.sleep(2)
        while not stop[0]:
            try:
                d=os.read(fd,1<<20)
                if d: got.extend(d); continue
            except BlockingIOError: pass
            time.sleep(.005)
    h=threading.Thread(target=rd); h.start(); t0=time.time(); res=[0]*8
    hs=[threading.Thread(target=lambda i=i:res.__setitem__(i,req(2500))) for i in range(8)]; [x.start() for x in hs]; [x.join() for x in hs]; dt=time.time()-t0; time.sleep(max(0,2.6-dt)+.5); l=lost(); 
    n=sum(1 for x in bytes(got).split(b'\n') if x.startswith(b'GET /')); u.send_signal(signal.SIGTERM); u.wait(); stop[0]=1; h.join(); os.close(fd)
    print(m,'| FIFO: answered',sum(res),'in %.2fs'%dt,'delivered',n,'lost',l,'| ',end='')
    for sig in (signal.SIGTERM,signal.SIGKILL):
        out=[]
        for k in range(3):
            sp.run('rm -f /tmp/a2.log',shell=True); u=start(m,'/tmp/a2.log'); lo=sp.Popen(['/tmp/load','8080','3','40','1'],stdout=sp.PIPE,stderr=sp.DEVNULL,text=True); time.sleep(.7); 
            if sig==signal.SIGTERM: lo.wait(); a=total(); u.send_signal(sig)
            else: a=total(); os.killpg(u.pid,sig)
            u.wait(); time.sleep(.2); lo.kill(); lo.wait(); n=int(sp.run("grep -c '^GET' /tmp/a2.log",shell=True,capture_output=True,text=True).stdout or 0); out.append(max(0,a-n))
        print(sig.name,'missing',out,end=' ')
    print(flush=True)
