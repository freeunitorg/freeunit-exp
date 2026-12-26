#!/usr/bin/env python3
"""Behaviour of the emission path, in the container.  behave.py TEST MODE...
MODE: master | sync | async-drop | async-wait, and "+BYTES" for another buffer size, as async-drop+65536"""
import errno, json, os, re, selectors, signal, socket, subprocess, sys, threading, time
sys.path.insert(0, '/s')
from unitlib import *
RQ = b'GET /shop/item?id=%d HTTP/1.1\r\nHost: www.example.com\r\nUser-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131\r\nReferer: https://www.example.com/shop/list?page=2\r\n\r\n'
LINE = re.compile(rb'127\.0\.0\.1 - - \[[^\]]+\] "GET /shop/item\?id=(\d+) HTTP/1\.1" 200 0 "https://www\.example\.com/shop/list\?page=2" "Mozilla[^"]+Chrome/131"')
LOADLINE = re.compile(rb'127\.0\.0\.1 - - \[[^\]]+\] "GET /shop/item/12345\?id=12345&ref=home HTTP/1\.1" 200 0 "https://www\.example\.com/shop/list\?page=2" "Mozilla[^"]+Safari/537\.36"')
MARK = re.compile(rb'#freeunit: lost (\d+) record\(s\)')
def conf(mode, path, th=1):
    m, _, b = mode.partition('+'); c = config(th, 'text', path)
    if m != 'master':
        if m == 'sync': c['access_log']['buffer'] = 0
        elif b: c['access_log']['buffer'] = int(b)
        if m == 'async-wait': c['access_log']['overflow'] = 'wait'
    return c
def boot(mode, path, th=1, **k):
    p = start('master' if mode.startswith('master') else 'proto', **k); put(conf(mode, path, th)); return p
def check(data, rx=LINE):
    ids = []; marks = 0; bad = []
    for l in data.split(b'\n'):
        if not l: continue
        m = rx.fullmatch(l)
        if m: ids.append(m.group(1) if m.groups() else b''); continue
        k = MARK.fullmatch(l)
        if k: marks += int(k.group(1))
        else: bad.append(l[:120])
    return ids, marks, bad
def lost(): return json.loads(http('GET', '/status')[1]).get('access_log', {}).get('lost')
def stop(p, sig=signal.SIGQUIT):
    t = time.time(); p.send_signal(sig); p.wait(); return round(time.time() - t, 2)
class Client(threading.Thread):
    """N requests over 40 keep-alive connections; the answers and the longest wait are readable at any time."""
    def __init__(self, n, conns=40):
        super().__init__(daemon=True); self.n, self.conns, self.ok, self.err, self.worst, self.quit = n, conns, 0, 0, 0, False; self.times = []
    def run(self):
        sel = selectors.DefaultSelector(); sent = 0; at = {}
        for i in range(self.conns):
            s = socket.create_connection(('127.0.0.1', 8080)); s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1); sel.register(s, selectors.EVENT_READ)
            if sent < self.n: s.sendall(RQ % sent); sent += 1; at[s] = time.time()
        while at and not self.quit:
            for k, _ in sel.select(.1):
                s = k.fileobj
                try: d = s.recv(65536)
                except OSError: d = b''
                if s in at:
                    w = time.time() - at.pop(s); self.worst = max(self.worst, w)
                    if d.startswith(b'HTTP/1.1 200'): self.ok += 1
                    else: self.err += 1; sel.unregister(s); s.close(); continue
                if sent < self.n: s.sendall(RQ % sent); sent += 1; at[s] = time.time()
class Reader(threading.Thread):
    def __init__(self, fd): super().__init__(daemon=True); self.fd, self.data, self.quit = fd, b'', False
    def run(self):
        os.set_blocking(self.fd, False); parts = []
        while not self.quit:
            try: d = os.read(self.fd, 1 << 20)
            except BlockingIOError: time.sleep(.0005); continue
            if not d: time.sleep(.001); continue
            parts.append(d); self.data = parts
def out(test, mode, **k): print(json.dumps(dict(test=test, mode=mode, **k)), flush=True)

def late(mode, n):
    """A FIFO with a reader that does not read for 2 seconds."""
    f = '/tmp/fifo'
    if os.path.exists(f): os.unlink(f)
    os.mkfifo(f); fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK); p = boot(mode, f)
    c = Client(n); c.start(); time.sleep(2); before = c.ok; r = Reader(fd); r.start(); c.join(20); time.sleep(.5)
    l = lost(); q = stop(p); time.sleep(.2); r.quit = True; r.join(); ids, marks, bad = check(b''.join(r.data))
    out('late-reader', mode, requests=n, answered_before_reader=before, answered=c.ok, errors=c.err, longest_wait_s=round(c.worst, 3), read=len(ids), twice=len(ids) - len(set(ids)),
        lost_counter=l, markers=marks, broken_lines=len(bad), exact=len(ids) + l == c.ok, quit_s=q)
def never(mode, n):
    """The reader never reads: does the server stop, and what does it say?"""
    f = '/tmp/fifo'
    if os.path.exists(f): os.unlink(f)
    os.mkfifo(f); fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK); p = boot(mode, f)
    c = Client(n); c.start(); time.sleep(2); l = lost(); q = stop(p); c.quit = True; d = b''
    while True:
        try: x = os.read(fd, 1 << 20)
        except BlockingIOError: break
        if not x: break
        d += x
    ids, marks, bad = check(d); log = [x.strip()[x.index('['):] for x in open('/tmp/u.log') if 'access log' in x][-1:]
    out('no-reader', mode, requests=n, answered=c.ok, in_pipe=len(ids), broken_lines=len(bad), lost_counter=l, quit_s=q, log=log)
def full(mode, n):
    """/small has 1 MiB: the disk gets full and later has space again."""
    path = '/small/access.log'; open('/small/ballast', 'wb').write(b'x' * 800000); p = boot(mode, path)
    c = Client(n); c.start(); c.join(20); l1 = lost(); s1 = os.path.getsize(path); os.unlink('/small/ballast'); time.sleep(.4); c2 = Client(5, 1); c2.start(); c2.join(5); time.sleep(.3)
    l = lost(); q = stop(p); ids, marks, bad = check(open(path, 'rb').read()); log = [x.strip()[x.index('['):] for x in open('/tmp/u.log') if 'access log' in x][:2]; os.unlink(path)
    out('full-disk', mode, requests=n + 5, answered=c.ok + c2.ok, longest_wait_s=round(c.worst, 3), size_when_full=s1, lost_when_full=l1, written=len(ids), lost_counter=l, markers=marks, broken_lines=[x.decode('latin1') for x in bad], exact=len(ids) + l == c.ok + c2.ok, quit_s=q, log=log)
def frozen(mode, n):
    """fsfreeze: each write() to the file system waits for 2 seconds.  /frz is an ext4 on a loop device."""
    path = '/frz/access.log'; p = boot(mode, path, 4); w = Client(200); w.start(); w.join(); time.sleep(.05)
    subprocess.run(['fsfreeze', '-f', '/frz'], check=True); t = time.time(); c = Client(n); c.start(); time.sleep(.3)
    p.send_signal(signal.SIGUSR1); time.sleep(.2); a = time.time(); st = []
    def ask():
        http('GET', '/status'); st.append(time.time() - a)
    q = threading.Thread(target=ask, daemon=True); q.start(); time.sleep(max(0, 2 - (time.time() - t))); before = c.ok
    subprocess.run(['fsfreeze', '-u', '/frz'], check=True); c.join(20); q.join(10); time.sleep(.4); l = lost(); qs = stop(p); ids, marks, bad = check(open(path, 'rb').read()); os.unlink(path)
    out('frozen-disk', mode, requests=n + 200, answered_while_frozen=before, answered=c.ok + w.ok, longest_wait_s=round(c.worst, 3), status_answer_s=round(st[0], 3) if st else None, written=len(ids), lost_counter=l, broken_lines=len(bad), exact=len(ids) + l == c.ok + w.ok, quit_s=qs)
def rotate(mode, n):
    """Rename and SIGUSR1 each 50 ms under load."""
    path = '/data/r.log'; p = boot(mode, path, 4); o = load(3, 40, 3); k = 0; time.sleep(.2)
    while o.poll() is None: k += 1; os.rename(path, path + '.%d' % k); p.send_signal(signal.SIGUSR1); time.sleep(.05)
    r = o.communicate()[0].split(); time.sleep(.3); l = lost(); stop(p); t = 0; m = 0; b = 0; used = 0
    for i in range(k + 1):
        f = path + ('.%d' % i if i else '')
        if not os.path.exists(f): continue
        ids, marks, bad = check(open(f, 'rb').read(), LOADLINE); t += len(ids); m += marks; b += len(bad); used += len(ids) > 0; os.unlink(f)
    out('rotate', mode, rotations=k, files_with_records=used, answered=int(r[0]), written=t, lost_counter=l, broken_lines=b, exact=t + l == int(r[0]))
def reconf(mode, n):
    """The configuration changes under load, with the same file: other settings, other number of threads; then the log goes away."""
    path = '/data/c.log'; p = boot('sync' if mode != 'master' else 'master', path, 4); o = load(3, 40, 4); k = 0; L = 0; seen = []
    ms = {'master': ['master'], 'two': ['sync', 'async-drop']}.get(mode, ['async-drop', 'async-wait', 'sync', 'async-drop+65536', 'async-wait+65536'])
    while o.poll() is None and k < 60: put(conf(ms[k % len(ms)], path, 2 + k % 4)); k += 1; time.sleep(.04)
    r = o.communicate()[0].split(); time.sleep(.3); R = proc(); fds = [os.readlink('/proc/%d/fd/%s' % (R, x)) for x in os.listdir('/proc/%d/fd' % R)]
    a = sum(path in x for x in fds); put(config(4, 'off', '')); time.sleep(.3); fds = [os.readlink('/proc/%d/fd/%s' % (R, x)) for x in os.listdir('/proc/%d/fd' % R)]
    ids, marks, bad = check(open(path, 'rb').read(), LOADLINE); alerts = [x.strip()[x.index('['):][:160] for x in open('/tmp/u.log') if '[alert]' in x][:3]; stop(p); os.unlink(path)
    out('reconfigure', mode, changes=k, answered=int(r[0]), written=len(ids), marked=marks, broken_lines=len(bad), missing=int(r[0]) - len(ids) - marks, open_before=a, open_after_removal=sum(path in x for x in fds), alerts=alerts, bad=[x.decode('latin1') for x in bad[:3]])
def kill(mode, n, sig=signal.SIGKILL):
    """The router ends under load.  The client knows which requests were answered."""
    path = '/data/k.log'; p = boot(mode, path, 4); R = proc(); c = Client(10 ** 9); c.start(); time.sleep(1)
    if sig == signal.SIGKILL: os.kill(R, sig)
    else: p.send_signal(sig)
    t = time.time(); time.sleep(.5); c.quit = True; c.join(3); time.sleep(.2); d = open(path, 'rb').read()
    try: q = stop(p)
    except Exception: q = None
    ids, marks, bad = check(d if sig == signal.SIGKILL else open(path, 'rb').read()); os.unlink(path)
    out('kill' if sig == signal.SIGKILL else 'quit-under-load', mode, answered=c.ok, written=len(set(ids)), missing=c.ok - len(set(ids)), broken_lines=len(bad))
def visible(mode, n):
    """The time from the answer to the record in the file, for single requests on an idle server and for pairs."""
    path = '/data/v.log'; p = boot(mode, path); s = socket.create_connection(('127.0.0.1', 8080)); a = []; b = []
    def one(v):
        z = os.path.getsize(path); s.sendall(RQ % 1); s.recv(4096); t = time.time()
        while os.path.getsize(path) == z: pass
        v.append((time.time() - t) * 1e3)
    for i in range(n): time.sleep(.03); one(a); one(b)
    stop(p); os.unlink(path); a.sort(); b.sort(); f = lambda v: [round(v[len(v) // 2], 3), round(v[int(len(v) * .99)], 3), round(v[-1], 3)]
    out('visible', mode, idle_ms_p50_p99_max=f(a), second_ms_p50_p99_max=f(b))
def shared(mode, n):
    """Another process writes lines to the same pipe."""
    f = '/tmp/fifo'
    if os.path.exists(f): os.unlink(f)
    os.mkfifo(f); fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK); p = boot(mode, f, 4); r = Reader(fd); r.start()
    o = subprocess.Popen([sys.executable, '-I', '-c', 'import os,time\nf=os.open("/tmp/fifo",os.O_WRONLY)\nl=b"OTHER"+b"x"*200+b"\\n"\ne=time.time()+2.5\nn=0\nwhile time.time()<e: os.write(f,l);n+=1\nprint(n)'], stdout=subprocess.PIPE, text=True)
    x = load(2, 40, 2).communicate()[0].split(); k = int(o.communicate()[0]); time.sleep(.3); l = lost(); stop(p); time.sleep(.2); r.quit = True; r.join(); d = b''.join(r.data)
    oth = len(re.findall(rb'^OTHERx{200}$', d, re.M)); ids, marks, bad = check(re.sub(rb'^OTHERx{200}\n', b'', d, flags=re.M), LOADLINE)
    out('shared-pipe', mode, answered=int(x[0]), read=len(ids), lost_counter=l, other_written=k, other_read=oth, broken_lines=len(bad), exact=len(ids) + l == int(x[0]))
T = dict(late=late, never=never, full=full, frozen=frozen, rotate=rotate, reconf=reconf, kill=kill, visible=visible, shared=shared)
name, _, n = sys.argv[1].partition(':')
for m in sys.argv[2:]:
    if name == 'quit': kill(m, 0, signal.SIGQUIT)
    else: T[name](m, int(n or 0))
