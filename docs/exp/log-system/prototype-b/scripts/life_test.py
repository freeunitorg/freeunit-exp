#!/usr/bin/env python3
"""life_test.py <tree> <case> <name> [access_log members as JSON]

Cases:
  rotate   load for 4 s; at 1 s and at 2.5 s the file is renamed and SIGUSR1 is sent.  All records must be whole
           and records + lost must equal the answers (plus the requests in flight at the end).
  reconf   load for 4 s; at 1.5 s the configuration loses its access log, at 2.5 s it gets one with another path.
           The router must close the first file and no line may be torn.
  quit     16 clients; at 1.5 s SIGQUIT to the main process.  missing = answers that have no record.
  term     the same with SIGTERM.
  kill     the same with SIGKILL to the router process.
  idle     one request on an idle server, 20 times: how late is the record in the file (ms, median and max).
"""
import sys, os, time, json, subprocess, glob, signal, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ut

tree, case, name = sys.argv[1], sys.argv[2], sys.argv[3]
extra = json.loads(sys.argv[4]) if len(sys.argv) > 4 else {}
LOG = '/tmp/access.log'
for f in glob.glob('/tmp/access*.log*'): os.unlink(f)

def al(path=LOG):
    if tree == 'master' and not extra: return path
    d = {"path": path}; d.update(extra); return d

p = ut.start(tree)
ut.conf(al(), threads=4)
R = ut.router_pid()

def count(files):
    rec = mark = msum = bad = 0
    for f in files:
        a, b, c, d = ut.lines(f); rec += a; mark += b; msum += c; bad += d
    return rec, mark, msum, bad

if case in ('rotate', 'reconf'):
    ld = subprocess.Popen(['/tmp/load2', '8080', '3', '40', '4'], stdout=subprocess.PIPE)
    if case == 'rotate':
        time.sleep(1.0); os.rename(LOG, LOG + '.1'); os.kill(ut.main_pid(), signal.SIGUSR1)
        time.sleep(1.5); os.rename(LOG, LOG + '.2'); os.kill(ut.main_pid(), signal.SIGUSR1)
    else:
        time.sleep(1.5); ut.conf(None, threads=4)
        time.sleep(1.0); ut.conf(al('/tmp/access2.log'), threads=4)
    out = ld.communicate()[0].decode().split()
    answers = int(out[out.index('total') + 1]); bad_answers = int(out[3])
    time.sleep(0.5)
    st = ut.status()
    fds = [os.readlink('/proc/%d/fd/%s' % (R, f)) for f in os.listdir('/proc/%d/fd' % R)]
    open_logs = sorted(set(f for f in fds if 'access' in f))
    same_router = (ut.router_pid() == R)
    p.send_signal(signal.SIGQUIT); p.wait()
    files = sorted(glob.glob('/tmp/access*.log*'))
    rec, mark, msum, bad = count(files)
    per = ' '.join('%s=%d' % (os.path.basename(f), ut.lines(f)[0]) for f in files)
    print("%-28s %-7s answers=%d bad_answers=%d records=%d [%s] lost=%s markers=%d bad_lines=%d records+lost-answers=%d router_alive=%s open_log_fds=%s" % (
        name, case, answers, bad_answers, rec, per, st.get('lost'), mark, bad, rec + st.get('lost', 0) - answers, same_router, open_logs))

elif case in ('quit', 'term', 'kill'):
    cl = [ut.Client() for i in range(16)]
    for c in cl: c.start()
    time.sleep(1.5)
    if case == 'kill':
        os.kill(R, signal.SIGKILL)
    else:
        p.send_signal(signal.SIGQUIT if case == 'quit' else signal.SIGTERM)
    time.sleep(0.3)
    for c in cl: c.stop = True
    if case == 'kill':
        time.sleep(0.5); p.send_signal(signal.SIGTERM)
    p.wait()
    time.sleep(0.2)
    answers = sum(c.ok for c in cl)
    rec, mark, msum, bad = count([LOG])
    print("%-28s %-7s answers=%d records=%d missing=%d bad_lines=%d" % (name, case, answers, rec, max(0, answers - rec), bad))

elif case == 'idle':
    import socket
    d = []
    for i in range(20):
        time.sleep(0.15)
        before = os.path.getsize(LOG) if os.path.exists(LOG) else 0
        s = socket.create_connection(('127.0.0.1', 8080)); s.sendall(ut.RQ); s.recv(4096); t0 = time.time()
        while (os.path.getsize(LOG) if os.path.exists(LOG) else 0) == before and time.time() - t0 < 5: pass
        d.append((time.time() - t0) * 1000); s.close()
    p.send_signal(signal.SIGQUIT); p.wait()
    print("%-28s idle    record_delay_ms median=%.2f max=%.2f" % (name, statistics.median(d), max(d)))
