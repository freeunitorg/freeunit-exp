#!/usr/bin/env python3
"""workers.py SET [REPS]: ngtcp2 on two router engines, a UDP socket for each.

  rebind  clients behind a relay that changes their address each second
  nobpf   the same with bpf, where the kernel or a sandbox refuses the program or
          ignores it
  grow    listen_threads goes from 1 to 2 while clients work
  shrink  listen_threads goes from 2 to 1 while clients work and new ones come
  again   ... and back to 2 while the old engine still has connections
  leave   listen_threads goes from 2 to 1; clients that follow GOAWAY and others
  detour  every datagram takes the detour, at three rates of 1 MB files
  h1      latency of one HTTP/1.1 client beside HTTP/3 on 1 and 2 engines
  asan    engines come and go in a build with AddressSanitizer
          (ASAN=1 ./build-unit.sh ngtcp2 ossl35)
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
    def __init__(self, threads, steer='hash', forward=0, workers=2, env=()):
        os.environ['THREADS'] = str(threads)
        super().__init__(PAIR, 'engine', [E0, 'NXT_H3LAB_WORKERS=%d' % workers,
                         'NXT_H3LAB_STEER=' + steer, 'NXT_H3LAB_FORWARD=%d' % forward] + list(env))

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


def nobpf(reps):
    rebind(reps, 'workers_nobpf', ('EPERM', 'silent'))


def rebind(reps, name='workers_rebind', ways=('hash, drop', 'hash, forward', 'bpf, drop')):
    for rep in range(reps):
        for v in ways:
            if v in WAYS:
                s = Workers(2, *WAYS[v])
            else:
                os.environ['NOBPF'] = v
                s = Workers(2, 'bpf', 1)
                del os.environ['NOBPF']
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
            r['log'] = [x.split('h3lab: ')[1].strip() for x in open('run/%s/unit.log' % s.name) if '[warn]' in x and 'h3lab: ' in x]
            rec(name, v=v, rep=rep, r=r, stats=st)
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


def threads_of(s):
    return len(os.listdir('/proc/%d/task' % s.pid))


def shrink(reps, way=('2', '1')):
    """Old clients work for 5 s.  listen_threads changes at 1.5 s; from then on
    one new client comes every 50 ms, does 5 requests and leaves."""
    name = 'workers_shrink' if len(way) == 2 else 'workers_again'
    for rep in range(reps):
        for drain in ('close', 'wait'):
            s = Workers(2, 'bpf', 0, 4, ['NXT_H3LAB_DRAIN=' + drain])
            before = threads_of(s)
            old = {}
            t = threading.Thread(target=lambda: old.update(paced(s.port, 64, 50, 5, '2')))
            t.start()
            time.sleep(1.5)
            for n in way[1:]:
                subprocess.run(['./run-unit.sh', 'reconf', s.name, n], env=s.env)
                time.sleep(0.5)
            during = threads_of(s)
            new = []
            while t.is_alive() and len(new) < 40:
                t0 = time.monotonic()
                r = subprocess.run(['taskset', '-c', '3', 'timeout', '5', 'bin/h2load', '--h3', '-n', '5', '-c', '1',
                                    'https://127.0.0.1:%d/1000' % s.port], capture_output=True, text=True).stdout
                new.append((' 5 succeeded' in r, time.monotonic() - t0))
                time.sleep(0.05)
            t.join()
            time.sleep(0.5)
            after = threads_of(s)
            st = s.stop()
            log = [x.split('h3lab: ')[1] for x in open('run/%s/unit.log' % s.name) if 'h3lab: worker' in x]
            r = {'old_share': old['share'], 'new_ok': sum(o for o, _ in new), 'new': len(new),
                 'new_max_s': round(max(d for _, d in new), 3), 'threads': [before, during, after],
                 'foreign': total(st, 'foreign'), 'handed': total(st, 'handed'), 'log': [x.strip() for x in log]}
            rec(name, v=drain, rep=rep, r=r, stats=st)
            print('   ', r, flush=True)


def leave(reps):
    """After 1.5 s one of two engines leaves.  64 clients with 50 requests/s each, or 16 that
    always load 1 MB.  "follow" clients come again after GOAWAY or a close, like a browser;
    stock h2load only stops.  "slow": 8 downloads of 10 MB over 200 Mbit/s, 3.4 s in all."""
    loads = {'1 KB': ['-c', '64', '--rps', '50', '-D', '4', '1000'], '1 MB': ['-c', '16', '-D', '4', '1000000'],
             'slow': ['-c', '8', '-n', '8', '10000000']}
    for rep in range(reps):
        for v, load, drain, limit, follow in (
                ('close', '1 KB', 'close', 0, 1), ('GOAWAY', '1 KB', 'wait', 30000, 1), ('GOAWAY, stock client', '1 KB', 'wait', 30000, 0),
                ('close', '1 MB', 'close', 0, 1), ('GOAWAY', '1 MB', 'wait', 30000, 1),
                ('close', 'slow', 'close', 0, 0), ('GOAWAY', 'slow', 'wait', 30000, 0), ('GOAWAY, limit 1 s', 'slow', 'wait', 1000, 0)):
            s = Workers(2, 'bpf', 0, 4, ['NXT_H3LAB_DRAIN=' + drain, 'NXT_H3LAB_DRAIN_MS=%d' % limit])
            port, relay = s.port, None
            if load == 'slow':
                port = 14200 + rep
                relay = subprocess.Popen(['taskset', '-c', '2', 'bin/udprelay', str(port), str(s.port), '--delay-ms', '10',
                                          '--rate-mbit', '200', '--seed', '1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                time.sleep(0.2)
            env = dict(os.environ, **({'H2LOAD_RECONNECT': '1'} if follow else {}))
            a = loads[load]
            c = subprocess.Popen(['taskset', '-c', '2,3', 'bin/h2load', '--h3', '-m', '1', '-t', '1'] + a[:-1]
                                 + ['https://127.0.0.1:%d/%s' % (port, a[-1])], stdout=subprocess.PIPE, text=True, env=env)
            time.sleep(1.5)
            before, t0 = threads_of(s), time.monotonic()
            subprocess.run(['./run-unit.sh', 'reconf', s.name, '1'], env=s.env)
            while threads_of(s) == before and time.monotonic() - t0 < 6:
                time.sleep(0.005)
            gone = time.monotonic() - t0
            out = c.communicate()[0]
            if relay:
                relay.terminate()
            m = re.search(r'reconnects (\d+) after GOAWAY, (\d+) after a close, (\d+) requests lost', out)
            n = re.search(r'(\d+) succeeded, (\d+) failed', out)
            s.stop()
            log = [x.split('h3lab: ')[1].strip() for x in open('run/%s/unit.log' % s.name) if 'h3lab: worker' in x]
            r = {'succeeded': int(n.group(1)), 'failed': int(n.group(2)), 'gone_s': round(gone, 3), 'log': log}
            if m:
                r.update(after_goaway=int(m.group(1)), after_close=int(m.group(2)), lost=int(m.group(3)))
            rec('workers_leave', v=v, load=load, rep=rep, r=r)
            print('   ', load, r, flush=True)


def again(reps):
    shrink(reps, ('2', '1', '2'))


def asan(reps):
    global PAIR
    PAIR = 'ngtcp2-ossl35-asan'
    os.environ['H2LOAD_RECONNECT'] = '1'
    for rep in range(reps):
        for v, drain, way in (('up and down', 'wait', (3, 1, 3, 2, 1, 4, 1)), ('2 1 2, close', 'close', (2, 1, 2)),
                              ('2 1 2, wait', 'wait', (2, 1, 2))):
            s = Workers(way[0], 'hash' if len(way) > 3 else 'bpf', 1, 6, ['NXT_H3LAB_DRAIN=' + drain])
            shares = []
            for n in way[1:]:
                old = {}
                t = threading.Thread(target=lambda: old.update(paced(s.port, 32, 50, 2, '2,3')))
                t.start()
                time.sleep(1)
                subprocess.run(['./run-unit.sh', 'reconf', s.name, str(n)], env=s.env)
                t.join()
                shares.append(old['share'])
            s.stop()
            logs = [x for f in ('unit.log', 'stdout') for x in open('run/%s/%s' % (s.name, f))]
            bad = [x.strip()[:300] for x in logs if re.search(r'Sanitizer|\[(alert|emerg|crit)\]', x)]
            rec('workers_asan', v=v, rep=rep, threads=way, r={'shares': shares, 'reports': bad})
            print('   ', shares, bad, flush=True)


def detour(reps):
    for rep in range(reps):
        for v, steer, fwd in (('2, bpf', 'bpf', 0), ('2, all forwarded', 'wrong', 1)):
            s = Workers(2, steer, fwd)
            warm(s)
            for size, rps in (('300/s', 20), ('600/s', 38), ('full', 0)):
                a = ['-c', '16', '-m', '2'] + (['--rps', str(rps)] if rps else [])
                rec('workers_detour', v=v, rep=rep, size=size, r=bench(s, '1000000', a, dur='3'))
            s.stop()


def h1(reps, only=None):
    # The raw percentiles count: the probe asks each 2 ms, so when an answer takes
    # longer, the others are late because of the queue in the probe.
    short = ['NXT_H3LAB_YIELD=poll', 'NXT_H3LAB_BUDGET=1']
    loads = {'none': None, '1M full': ['-c', '16', '-m', '1', '1000000'], '100B 60k/s': ['-c', '64', '-m', '4', '--rps', '940', '100'],
             '100B full': ['-c', '64', '-m', '4', '100']}
    for rep in range(reps):
        for v, a in (('1 engine', (1, 'hash', 0, 1)), ('1 engine, short turns', (1, 'hash', 0, 1, short)),
                     ('2 engines', (2, 'bpf', 0)), ('2 engines, short turns', (2, 'bpf', 0, 2, short)), ('1 engine, own HTTP/3 thread', None)):
            if only and v != only:
                continue
            if a:
                s = Workers(*a)
            else:
                os.environ['THREADS'] = '1'
                s = Unit(PAIR, 'thread', [E0, 'NXT_H3LAB_CPU=1'])
            warm(s)
            for name, l in loads.items():
                c = None
                if l:
                    c = subprocess.Popen(['taskset', '-c', '2,3', 'bin/h2load', '--h3', '-D', '3', '--warm-up-time', '1',
                                          '-t', '2'] + l[:-1] + ['https://127.0.0.1:%d/%s' % (s.port, l[-1])],
                                         stdout=subprocess.PIPE, text=True)
                    time.sleep(1.3)
                p = subprocess.run(['taskset', '-c', '3', 'bin/h1probe', '-i', '2', '-t', '2', '127.0.0.1', str(s.base),
                                    '/100'], capture_output=True, text=True).stdout.splitlines()[0]
                rate = None
                if c:
                    m = re.search(r'([\d.]+) req/s', c.communicate()[0])
                    rate = m and float(m.group(1))
                p = json.loads(p)
                rec('workers_h1', v=v, size=name, rep=rep, h3_req_s=rate, probe=p)
                print('    ', rate, p.get('raw_p50'), p.get('raw_p99'), flush=True)
            s.stop()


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
    {'rebind': rebind, 'nobpf': nobpf, 'grow': grow, 'shrink': shrink, 'again': again, 'leave': leave, 'detour': detour, 'h1': h1, 'asan': asan, 'load': load}[sys.argv[1]](int(sys.argv[2]) if len(sys.argv) > 2 else 1, *sys.argv[3:])
