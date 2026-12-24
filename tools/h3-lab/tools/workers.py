#!/usr/bin/env python3
"""workers.py SET [REPS]: ngtcp2 on two router engines, a UDP socket for each.

  rebind  clients behind a relay that changes their address each second
  grow    listen_threads goes from 1 to 2 while clients work
  load    full load on 1 and 2 engines; appends to results/workers_SET.jsonl

CPU plan (4 cores): router engines on 0 and 1, clients on 2,3; the relay of
"rebind" is on 2.
"""
import json, os, re, subprocess, sys, threading, time
from measure import Unit, bench, rec, warm

PAIR = 'ngtcp2-ossl35'
E0 = 'NXT_H3LAB_ENGINE_CPU=0'
WAYS = {
    'hash, drop': ('hash', 0),
    'hash, forward': ('hash', 1),
    'bpf, drop': ('bpf', 0),
    'bpf, forward': ('bpf', 1),
    'wrong, forward': ('wrong', 1),
}


class Workers(Unit):
    def __init__(self, threads, steer='hash', forward=0, workers=2):
        os.environ['THREADS'] = str(threads)
        super().__init__(PAIR, 'engine', [E0, 'NXT_H3LAB_WORKERS=%d' % workers,
                         'NXT_H3LAB_STEER=' + steer, 'NXT_H3LAB_FORWARD=%d' % forward])

    def stop(self):
        """One record for each worker."""
        s = subprocess.run(['./run-unit.sh', 'stop', self.name], env=self.env,
                           capture_output=True, text=True).stdout
        r = [json.loads(x) for x in s.splitlines() if x.startswith('{')]
        return [{**a, **b} for a, b in zip(r[::2], r[1::2])]


def total(st, key):
    return sum(x[key] for x in st)


def paced(port, clients, rps, dur, cpus):
    """Requests at a fixed rate.  A client that waits for an answer sends no
    more, so the answered share tells how many connections are stuck."""
    r = subprocess.run(['taskset', '-c', cpus, 'bin/h2load', '--h3', '-D', str(dur), '-c', str(clients),
                        '-m', '1', '--rps', str(rps), '-t', '1', 'https://127.0.0.1:%d/1000' % port],
                       capture_output=True, text=True, timeout=dur + 30).stdout
    m = re.search(r'(\d+) succeeded', r)
    n = int(m.group(1)) if m else 0
    return {'answered': n, 'share': round(n / (clients * rps * dur), 3)}


def rebind(reps):
    for rep in range(reps):
        for v in ('hash, drop', 'hash, forward', 'bpf, drop'):
            s = Workers(2, *WAYS[v])
            port = 14200 + rep
            relay = subprocess.Popen(['taskset', '-c', '2', 'bin/udprelay', str(port), str(s.port),
                                      '--rebind-ms', '1000', '--seed', str(rep + 1)],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            time.sleep(0.3)
            r = paced(port, 64, 50, 5, '3')
            relay.terminate()
            r['rebinds'] = json.loads(relay.communicate()[0])['rebinds']
            st = s.stop()
            r.update(foreign=total(st, 'foreign'), fwd_in=total(st, 'fwd_in'), rx=total(st, 'rx_dgrams'))
            rec('workers_rebind', v=v, rep=rep, r=r, stats=st)
            print('   ', r, flush=True)


def grow(reps):
    for rep in range(reps):
        for v in ('hash, drop', 'hash, forward', 'bpf, drop'):
            s = Workers(1, *WAYS[v])
            t = threading.Timer(2, lambda: subprocess.run(['./run-unit.sh', 'reconf', s.name, '2'], env=s.env))
            t.start()
            r = paced(s.port, 64, 50, 5, '2,3')
            t.join()
            r2 = paced(s.port, 64, 50, 1, '2,3')
            st = s.stop()
            r.update(foreign=total(st, 'foreign'), rx=total(st, 'rx_dgrams'), share_after=r2['share'],
                     conns=[x['conns'] for x in st])
            rec('workers_grow', v=v, rep=rep, r=r, stats=st)
            print('   ', r, flush=True)


def load(reps):
    cases = {'1 engine': (1, 'hash', 0, 1), '2, hash': (2, 'hash', 0), '2, bpf': (2, 'bpf', 0),
             '2, all forwarded': (2, 'wrong', 1)}
    sizes = {'100': ['-c', '64', '-m', '4'], '10000': ['-c', '64', '-m', '4'], '1000000': ['-c', '16', '-m', '2']}
    for rep in range(reps):
        for v, a in cases.items():
            s = Workers(*a)
            warm(s)
            for size, args in sizes.items():
                rec('workers_load', v=v, rep=rep, size=size, r=bench(s, size, args, dur='2'))
            st = s.stop()
            rec('workers_load_stats', v=v, rep=rep, stats=st)
            print('    reqs', [x['reqs'] for x in st], 'foreign', total(st, 'foreign'), flush=True)


if __name__ == '__main__':
    {'rebind': rebind, 'grow': grow, 'load': load}[sys.argv[1]](int(sys.argv[2]) if len(sys.argv) > 2 else 1)
