#!/usr/bin/env python3
"""The per-route switch: which requests are logged?  Runs on the prototype."""
import signal, sys, time; sys.path.insert(0, '/s')
from unitlib import *
def get(path):
    s = socket.create_connection(('127.0.0.1', 8080)); s.sendall(b'GET ' + path + b' HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n'); r = s.recv(4096); s.close(); return int(r.split()[1])
os.makedirs('/tmp/www', exist_ok=True); open('/tmp/www/file', 'w').write('x'); f = '/tmp/r.log'; p = start('proto')
R = {"main": [{"match": {"uri": "/health"}, "action": {"return": 200, "access_log": False}},
              {"match": {"uri": "/quiet/*"}, "action": {"pass": "routes/inner", "access_log": False}},
              {"match": {"uri": "/static/*"}, "action": {"share": "/tmp/none", "access_log": False, "fallback": {"return": 204, "access_log": True}}},
              {"match": {"uri": "/file"}, "action": {"share": "/tmp/www$uri", "access_log": False, "fallback": {"return": 404}}},
              {"match": {"uri": "/error"}, "action": {"return": 500, "access_log": False}},
              {"match": {"uri": "/logged"}, "action": {"return": 200}}],
     "inner": [{"match": {"uri": "/quiet/loud"}, "action": {"return": 200, "access_log": True}}, {"action": {"return": 200}}]}
put({"listeners": {"127.0.0.1:8080": {"pass": "routes/main"}}, "routes": R, "access_log": {"path": f, "format": "$uri $status"}})
for u in (b'/health', b'/quiet/a', b'/quiet/loud', b'/static/x', b'/file', b'/error', b'/logged', b'/no-route'): print(u.decode(), get(u))
time.sleep(.1); print('--- log'); print(open(f).read()); p.send_signal(signal.SIGQUIT); p.wait()
p = start('proto')
for a in ({"path": f, "buffer": 1000}, {"path": f, "overflow": "block"}, {"path": f, "buffer": 65536, "overflow": "wait"}): print(a, http('PUT', '/config', {"access_log": a})[1].replace('\r\n', ' ')[:190])
print('action string', http('PUT', '/config', {"routes": [{"action": {"return": 200, "access_log": "off"}}]})[1].replace('\r\n', ' ')[:190]); p.send_signal(signal.SIGQUIT); p.wait()
