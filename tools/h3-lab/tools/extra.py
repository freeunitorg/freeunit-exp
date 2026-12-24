#!/usr/bin/env python3
"""extra.py: single questions. Same CPU plan as measure.py."""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from measure import *
what = sys.argv[1]
if what == 'rebind0':
    s = Lab('ossl41', {'LAB_OSSL_SPLIT': '0'}); warm(s)
    b = relayed(s, '1000000', ['-c', '10', '-m', '1'], ['--delay-ms', '10', '--rate-mbit', '200', '--queue-kb', '512', '--rebind-ms', '1000'])
    rec('extra', v='ossl41 split0', size='rebind', r=b); s.stop()
if what == 'gso':
    for rep in range(2):
        for env in ({}, {'LAB_GSO': '0', 'LAB_GRO': '0'}):
            s = Lab('ngtcp2-ossl35', env); warm(s)
            for size in ('100', '1000000'):
                rec('extra', v='ngtcp2-ossl35 ' + str(env), rep=rep, size=size, r=bench(s, size))
            s.stop()
if what == 'idle':
    # One busy connection, with and without 1000 idle ones.
    for v, env in (('ngtcp2-ossl35', {}), ('ossl41', {'LAB_OSSL_SPLIT': '0'}), ('ossl41', {})):
        s = Lab(v, env); warm(s)
        for idle in (0, 1000):
            h = None
            if idle:
                h = subprocess.Popen(['tools/h3idle', '--cpus', '1', '1000', '9', 'https://127.0.0.1:%d/100' % s.port],
                                     stdout=subprocess.PIPE, text=True)
                h.stdout.readline()          # READY
            rec('extra', v=v + str(env), size='100 with %d idle' % idle, r=bench(s, '100', ['-c', '1', '-m', '1', '-t', '1']))
            if h:
                h.wait()
        s.stop()
