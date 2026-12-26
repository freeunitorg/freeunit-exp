#!/usr/bin/env python3
"""Reproduces defects.  defects.py BINARY..."""
import json, os, signal, socket, subprocess, sys, time
sys.path.insert(0, '/s')
from unitlib import *
def get(path=b'/', n=1, port=8080):
    s = socket.create_connection(('127.0.0.1', port)); r = b''
    for _ in range(n): s.sendall(b'GET ' + path + b' HTTP/1.1\r\nHost: a\r\nCookie: sid=SECRET\r\n\r\n'); time.sleep(.02); r += s.recv(65536)
    s.close(); time.sleep(.08); return r
def rd(p): return open(p, 'rb').read().decode('latin1')
def show(b, name, v): print(json.dumps({'binary': b, 'defect': name, **v}), flush=True)
for b in sys.argv[1:]:
    # 1. a response header freezes the values that the log prints later
    os.makedirs('/tmp/www', exist_ok=True); open('/tmp/www/f', 'wb').write(b'x' * 5000)
    f = '/tmp/d1.log'; F = {"path": f, "format": "$body_bytes_sent $status $request_time"}
    for name, h in (('without', {}), ('with', {"X-Info": "$body_bytes_sent $status $request_time"})):
        p = start(b); put({"listeners": {"127.0.0.1:8080": {"pass": "routes"}}, "access_log": F, "routes": [{"action": {"share": "/tmp/www$uri", "response_headers": h}}]})
        get(b'/f'); time.sleep(.05); p.send_signal(signal.SIGQUIT); p.wait(); show(b, 'cached-by-response-header', {'response_headers': name, 'record': rd(f).strip()}); os.unlink(f)
    # 2. a full disk tears a line, the server restarts, the first record is glued to it
    f = '/small/a.log'; open('/small/ballast', 'wb').write(b'x' * (1 << 20) if False else b'x' * 1040000); c = config(1, 'text', f); p = start(b); put(c); get(b'/before', 300); l1 = json.loads(http('GET', '/status')[1]).get('access_log', {}).get('lost')
    p.send_signal(signal.SIGQUIT); p.wait(); os.unlink('/small/ballast'); tail = rd(f)[-40:]; p = start(b); put(c); get(b'/after', 2); l2 = json.loads(http('GET', '/status')[1]).get('access_log', {}).get('lost'); p.send_signal(signal.SIGQUIT); p.wait()
    x = [l for l in rd(f).split('\n') if '/after' in l]; show(b, 'torn-line-after-restart', {'file_ended_with': tail, 'first_line_after_restart': x[0], 'lost_after_restart': l2}); os.unlink(f)
    # 3. stdout is a socket, as under systemd with the journal; 4. stdout is a pipe, as in a container
    a, z = socket.socketpair()
    for name, o in (('socket (systemd, journald)', z), ('pipe (container)', subprocess.PIPE)):
        p = start(b, out=o); st, d = http('PUT', '/config', config(1, 'text', '/dev/stdout')); show(b, 'dev-stdout', {'stdout': name, 'status': st, 'answer': d.replace('\r\n', ' ')[:150], 'log': [x.strip()[x.index('['):] for x in open('/tmp/u.log') if 'stdout' in x][:1]}); p.send_signal(signal.SIGQUIT); p.wait()
    # 5. a loss marker in a JSON log
    f = '/tmp/fifo'
    if os.path.exists(f): os.unlink(f)
    os.mkfifo(f); fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK); p = start(b); c = config(1, 'object', f)
    if b.startswith('proto'): c['access_log']['buffer'] = 65536
    put(c); get(b'/', 0); s = socket.create_connection(('127.0.0.1', 8080))
    for i in range(1500): s.sendall(b'GET / HTTP/1.1\r\nHost: a\r\n\r\n'); s.recv(4096)
    d = b''
    def drain():
        global d
        try:
            while True: d += os.read(fd, 1 << 16); time.sleep(.001)
        except BlockingIOError: pass
    for i in range(20): drain(); time.sleep(.01)
    s.sendall(b'GET / HTTP/1.1\r\nHost: a\r\n\r\n'); s.recv(4096); time.sleep(.1); drain(); bad = []
    for l in d.split(b'\n'):
        if l:
            try: json.loads(l)
            except ValueError: bad.append(l.decode())
    show(b, 'marker-in-json', {'lines': d.count(b'\n'), 'not_json': bad[:3]}); p.send_signal(signal.SIGQUIT); p.wait()
