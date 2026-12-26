"""Shared by bench.py and behave.py: start unitd in the container, configure it, read its CPU time."""
import glob, json, os, signal, socket, subprocess, sys, time
OBJ = {"timestamp": "$time_local", "http.request.method": "$method", "url.path": "$uri", "url.original": "$request_uri",
       "http.response.status_code": "$status", "http.response.body.size": "$body_bytes_sent", "client.address": "$remote_addr",
       "server.address": "$host", "user_agent.original": "$header_user_agent", "unit.request.id": "$request_id",
       "unit.request.duration": "$request_time"}
def http(method, path, body=None):
    b = b'' if body is None else json.dumps(body).encode()
    s = socket.socket(socket.AF_UNIX); s.settimeout(30); s.connect('/tmp/c.sock')
    s.sendall(b'%s %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n' % (method.encode(), path.encode(), len(b)) + b)
    r = b''
    while True:
        d = s.recv(65536)
        if not d: break
        r += d
    head, _, data = r.partition(b'\r\n\r\n')
    return int(head.split()[1]), data.decode()
def put(conf, path='/config'):
    st, data = http('PUT', path, conf)
    if st != 200: raise SystemExit('config refused: %s' % data)
def config(threads, fmt, dest):
    c = {"settings": {"listen_threads": threads}, "listeners": {"127.0.0.1:8080": {"pass": "routes"}},
         "routes": [{"action": {"return": 200}}]}
    if fmt != 'off':
        a = {"path": dest}
        if fmt == 'object': a["format"] = OBJ
        elif fmt == 'json': a["format"] = "json"
        c["access_log"] = a
    return c
def proc(name=b'unit: router'):
    for p in glob.glob('/proc/[0-9]*/cmdline'):
        try:
            if name in open(p, 'rb').read(): return int(p.split('/')[2])
        except OSError: pass
def cpu(pid):
    t = 0; sw = 0
    for p in glob.glob('/proc/%d/task/*' % pid):
        t += int(open(p + '/schedstat').read().split()[0])
        for l in open(p + '/status'):
            if 'ctxt_switches' in l: sw += int(l.split()[1])
    return t, sw
class Foreign:
    """The part of the machine that neither the server, the applications nor the client used, in percent of one CPU."""
    def busy(self):
        f = [int(x) for x in open('/proc/stat').readline().split()[1:]]
        return (f[0] + f[1] + f[2] + f[5] + f[6] + f[7]) * 1e7
    def own(self):
        t = 0
        for p in glob.glob('/proc/[0-9]*/stat'):
            try: f = open(p).read().rsplit(')', 1)[1].split()
            except OSError: continue
            t += (int(f[11]) + int(f[12]) + int(f[13]) + int(f[14])) * 1e7
        return t
    def __init__(self): self.a, self.b, self.t = self.busy(), self.own(), time.time()
    def end(self): return round(((self.busy() - self.a) - (self.own() - self.b)) / ((time.time() - self.t) * 1e9) * 100, 1)
def start(binary, env=None, pin='', out=subprocess.DEVNULL):
    os.makedirs('/tmp/st', exist_ok=True)
    for f in glob.glob('/tmp/st/*') + ['/tmp/c.sock', '/tmp/u.log']:
        if os.path.exists(f) and not os.path.isdir(f): os.unlink(f)
    e = dict(os.environ); e.update(env or {})
    cmd = ['/bin-a/%s/unitd' % binary, '--no-daemon', '--user', 'root', '--group', 'root', '--control', 'unix:/tmp/c.sock',
           '--state', '/tmp/st', '--log', '/tmp/u.log', '--pid', '/tmp/u.pid', '--modulesdir', '/bin-a/%s/modules' % binary]
    if pin: cmd = ['taskset', '-c', pin] + cmd
    p = subprocess.Popen(cmd, stdout=out, stderr=open('/tmp/u.out', 'w'), env=e)
    for i in range(200):
        try: http('GET', '/config'); break
        except OSError: time.sleep(.02)
    return p
def load(threads, conns, secs, req='real', pause=0, pin=''):
    cl = ['taskset', '-c', pin] if pin else []
    return subprocess.Popen(cl + ['/tmp/load', '8080', str(threads), str(conns), str(secs), req, str(pause)], stdout=subprocess.PIPE, text=True)
