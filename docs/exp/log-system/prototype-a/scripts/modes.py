#!/usr/bin/env python3
"""One round of the mode table of DECISIONS.md, in the container.
modes.py LOAD SECS MODE...   LOAD: ret1 ret4 ret8 app4   MODE: off route-off sync async-drop async-wait master[-off]
FMT=text|object|json, DEST=ext4|shm|null, REQ=min|real from the environment."""
import json, os, signal, subprocess, sys, time
sys.path.insert(0, '/s')
from unitlib import *
loadname, secs = sys.argv[1], sys.argv[2]
th = int(loadname[3:]); app = loadname[:3] == 'app'
fmt = os.environ.get('FMT', 'text'); req = os.environ.get('REQ', 'real'); dest = os.environ.get('DEST', 'ext4')
path = {"ext4": "/data/access.log", "shm": "/dev/shm/access.log", "null": "/dev/null"}[dest]
os.makedirs('/tmp/app', exist_ok=True)
open('/tmp/app/wsgi.py', 'w').write('def application(e, s):\n    s("200 OK", [("Content-Length", "2")])\n    return [b"ok"]\n')
for mode in sys.argv[3:]:
    binary = mode.split('-')[0] if mode.startswith(('master', 'pr196')) else os.environ.get('BIN', 'proto')
    c = config(th, 'off' if mode.endswith('off') and mode != 'route-off' else fmt, path)
    act = {"pass": "applications/a"} if app else {"return": 200}
    if app: c['applications'] = {"a": {"type": "python", "path": "/tmp/app", "module": "wsgi", "processes": 4}}
    if mode == 'route-off': act["access_log"] = False
    if mode == 'sync': c['access_log']['buffer'] = 0
    if mode == 'async-wait': c['access_log']['overflow'] = 'wait'
    c['routes'] = [{"action": act}]
    p = start(binary, {}, '0' if th == 1 and not app else ''); put(c); time.sleep(.3)
    F = Foreign(); r = proc(); t0, s0 = cpu(r)
    o = load(3, 40, secs, req, 0, '1-3' if th == 1 and not app else '').communicate()[0].split()
    t1, s1 = cpu(r); fo = F.end(); n, bad = int(o[0]), int(o[1])
    st = json.loads(http('GET', '/status')[1]); lost = st.get('access_log', {}).get('lost')
    p.send_signal(signal.SIGQUIT); p.wait()
    lines = marks = 0
    if dest != 'null' and os.path.exists(path):
        lines = int(subprocess.run(['wc', '-l', path], capture_output=True, text=True).stdout.split()[0])
        marks = int(subprocess.run(['grep', '-ac', '^#freeunit: lost\\|unit.access_log.lost', path], capture_output=True, text=True).stdout or 0)
        os.unlink(path)
    w = lines - marks
    logged = mode not in ('off', 'route-off') and not mode.endswith('-off')
    print(json.dumps(dict(load=loadname, mode=mode, fmt=fmt, dest=dest, req=req, rps=round(n / float(o[2])), n=n, bad=bad, cpu_ns=round((t1 - t0) / n),
          foreign=fo, sw=round((s1 - s0) * 1000 / n, 2), p50=float(o[3]), p99=float(o[4]), p999=float(o[5]), max=float(o[6]), written=w, dropped=lost or 0,
          exact=(w + (lost or 0) == n + bad) if logged and dest != 'null' else (w == 0))), flush=True)
