#!/usr/bin/env python3
"""full_test.py <tree> <name> [access_log members as JSON]: a full disk.  The log path is /dev/full, where every
write() fails with ENOSPC.  20000 requests on 4 connections.  All must be answered, all records must be counted
as lost, and the router must not spin: its CPU time is printed."""
import sys, os, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ut
tree, name = sys.argv[1], sys.argv[2]
extra = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
p = ut.start(tree)
al = {"path": "/dev/full"}; al.update(extra)
ut.conf(al if extra or tree != 'master' else "/dev/full", threads=1)
R = ut.router_pid()
def cpu(): return sum(int(x) for x in open('/proc/%d/stat' % R).read().split()[13:15])
c0 = cpu(); t0 = time.time()
cl = [ut.Client(n=5000) for i in range(4)]
for c in cl: c.start()
for c in cl: c.join(20)
t1 = time.time(); time.sleep(1.0); c1 = cpu()
st = ut.status()
warn = sum(1 for l in open('/tmp/u.log', errors='replace') if 'lost' in l)
p.send_signal(15); p.wait()
print("%-28s answers=%d seconds=%.2f status_lost=%s status_written=%s router_cpu_ticks=%d warning_lines=%d" % (
    name, sum(c.ok for c in cl), t1 - t0, st.get('lost'), st.get('written', '-'), c1 - c0, warn))
