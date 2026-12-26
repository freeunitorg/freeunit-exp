#!/usr/bin/env python3
"""Load, configuration changes, rotation, a slow pipe and quit on a sanitizer build.  san.py BINARY"""
import sys, os, time, signal, subprocess
sys.path.insert(0, '/s'); sys.argv = [sys.argv[0], 'none', *sys.argv[1:]]
from unitlib import *
b = sys.argv[2]; env = {'TSAN_OPTIONS': 'log_path=/tmp/san halt_on_error=0 second_deadlock_stack=1', 'ASAN_OPTIONS': 'log_path=/tmp/san detect_leaks=0', 'UBSAN_OPTIONS': 'log_path=/tmp/san print_stacktrace=1'}
def c(th, path, **k):
    x = config(th, k.pop('fmt', 'text'), path); x['access_log'].update(k); return x
p = start(b, env); time.sleep(3); f = '/tmp/fifo'; os.mkfifo(f); fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK)
V = [c(4, '/tmp/a.log'), c(2, '/tmp/a.log', overflow='wait', buffer=65536), c(3, '/tmp/a.log', fmt='json'), c(4, '/tmp/b.log', fmt='object', buffer=65536), c(4, '/tmp/a.log', buffer=0), c(5, f, buffer=65536), c(4, f, overflow='wait', buffer=65536), config(4, 'off', '')]
put(V[0]); o = load(3, 40, 16); i = 0
while o.poll() is None:
    put(V[i % len(V)]); i += 1
    for _ in range(4):
        time.sleep(.1); p.send_signal(signal.SIGUSR1)
        try:
            while os.read(fd, 1 << 16): pass
        except BlockingIOError: pass
print(b, 'router', proc(), 'changes', i, 'load', o.communicate()[0].strip()); p.send_signal(signal.SIGQUIT); p.wait()
import glob
t = ''.join(open(x).read() for x in glob.glob('/tmp/san*')); print('reports:', t.count('WARNING: ThreadSanitizer') + t.count('ERROR: AddressSanitizer') + t.count('runtime error'))
import re
seen = {}
for r in re.split(r'(?=WARNING: ThreadSanitizer|ERROR: AddressSanitizer)', t)[1:]:
    fr = [x for x in re.findall(r'#\d+ (nxt_\w+)', r)][:8]; k = r.split('(pid')[0].strip()[:60] + ' | ' + ' < '.join(fr[:4]) + ('  ACCESSLOG' if 'access_log' in r else ''); seen[k] = seen.get(k, 0) + 1
for k, v in sorted(seen.items(), key=lambda x: ('ACCESSLOG' not in x[0], -x[1]))[:25]: print(v, k)
open('/data/san-%s.txt' % b, 'w').write(t)
for l in open('/tmp/u.log'):
    if '[alert]' in l: print(l.strip()[:200])
