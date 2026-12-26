"""ut.py: helpers for the functional tests of the access log prototype (run inside the container)."""
import os, socket, subprocess, time, json, re, signal, threading

SOCK = '/tmp/c.sock'

def start(tree, env=None):
    subprocess.call(['pkill', '-x', 'unitd']); time.sleep(0.2)
    for f in os.listdir('/tmp/st') if os.path.isdir('/tmp/st') else []:
        p = os.path.join('/tmp/st', f)
        if os.path.isfile(p): os.unlink(p)
    os.makedirs('/tmp/st', exist_ok=True)
    for f in (SOCK, '/tmp/u.log'):
        if os.path.exists(f): os.unlink(f)
    e = dict(os.environ); e.update(env or {})
    u = '/w/%s/build/sbin/unitd' % tree
    p = subprocess.Popen([u, '--no-daemon', '--user', 'root', '--group', 'root', '--modulesdir', '/w/%s/build/lib/unit/modules' % tree,
                          '--control', 'unix:' + SOCK, '--statedir', '/tmp/st', '--log', '/tmp/u.log', '--pid', '/tmp/u.pid'],
                         env=e, stdout=open('/tmp/u.out', 'w'), stderr=subprocess.STDOUT)
    for i in range(50):
        if os.path.exists(SOCK): break
        time.sleep(0.1)
    return p

def ctl(method, path, body=None):
    s = socket.socket(socket.AF_UNIX); s.connect(SOCK)
    b = json.dumps(body).encode() if body is not None else b''
    s.sendall(('%s %s HTTP/1.1\r\nHost: x\r\nConnection: close\r\nContent-Length: %d\r\n\r\n' % (method, path, len(b))).encode() + b)
    r = b''
    while True:
        d = s.recv(65536)
        if not d: break
        r += d
    return r.split(b'\r\n\r\n', 1)[1].decode()

def conf(access_log, threads=1, action=None):
    c = {"settings": {"listen_threads": threads}, "listeners": {"127.0.0.1:8080": {"pass": "routes"}},
         "routes": [{"action": action or {"return": 200}}]}
    if access_log is not None: c["access_log"] = access_log
    r = ctl('PUT', '/config', c)
    assert 'success' in r, r
    return r

def status():
    st = json.loads(ctl('GET', '/status'))
    return st.get('access_log', {})

def router_pid():
    out = subprocess.check_output(['ps', '-eo', 'pid,args']).decode()
    for l in out.splitlines():
        if 'unit: router' in l: return int(l.split()[0])

def main_pid():
    return int(open('/tmp/u.pid').read())

RQ = b'GET / HTTP/1.1\r\nHost: a\r\n\r\n'

class Client(threading.Thread):
    """One keep-alive connection that sends requests one after another until told to stop or until n answers."""
    def __init__(self, n=None, timeout=0.5):
        super().__init__(daemon=True); self.n = n; self.ok = 0; self.times = []; self.stop = False; self.timeout = timeout; self.err = 0
    def run(self):
        try:
            s = socket.create_connection(('127.0.0.1', 8080)); s.settimeout(self.timeout)
        except OSError:
            self.err += 1; return
        while not self.stop and (self.n is None or self.ok < self.n):
            try:
                s.sendall(RQ)
            except OSError:
                self.err += 1; return
            buf = b''
            while not self.stop or buf:
                try:
                    d = s.recv(4096)
                except socket.timeout:
                    if self.stop: return
                    continue
                except OSError:
                    self.err += 1; return
                if not d: self.err += 1; return
                buf += d
                if b'\r\n\r\n' in buf: break
            else:
                return
            if buf.startswith(b'HTTP/1.1 200'):
                self.ok += 1; self.times.append(time.time())

def lines(path):
    """(records, marker lines, sum of the counts in the markers, lines that are not whole)"""
    rec = mark = msum = bad = 0
    if not os.path.exists(path): return 0, 0, 0, 0
    data = open(path, 'rb').read()
    if data and not data.endswith(b'\n'): bad += 1
    for l in data.split(b'\n'):
        if not l: continue
        m = re.match(rb'#freeunit: lost (\d+) record', l)
        if m: mark += 1; msum += int(m.group(1)); continue
        if re.match(os.environ.get('ALOG_RE', r'^127\.0\.0\.1 - - \[[^\]]+\] "GET / HTTP/1\.1" 200 0 "-" "-"$').encode(), l): rec += 1
        else: bad += 1
    return rec, mark, msum, bad
