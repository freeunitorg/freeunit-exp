#!/usr/bin/env python3
"""measure.py SET: runs one set of the comparison, appends to results/SET.jsonl.

CPU plan (4 cores): server on 0 (a second server thread on 1), client on 2,3.
Repetitions are the outer loop, so that slow drift of the machine hits every
variant alike.
"""
import json, os, re, signal, subprocess, sys, time
L = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(L)
CERT = ['lab/cert.pem', 'lab/key.pem']
LOADS = {'100': ['-c', '8', '-m', '16'], '10000': ['-c', '8', '-m', '16'],
         '1000000': ['-c', '4', '-m', '4']}
port = [14300]


class Lab:
    """A standalone server."""
    def __init__(self, name, env=None, cpu='0'):
        port[0] += 1
        self.port = port[0]
        self.name = name
        self.err = open('/tmp/lab.err', 'w+')
        self.p = subprocess.Popen(['taskset', '-c', cpu, 'bin/lab-' + name, str(self.port)] + CERT,
                                  env={**os.environ, **(env or {})}, stderr=self.err)
        for _ in range(100):
            time.sleep(0.1)
            if 'ready' in open('/tmp/lab.err').read():
                break
        else:
            sys.exit('no start: ' + name)
        self.pid = self.p.pid

    def stop(self):
        self.p.send_signal(signal.SIGTERM)
        self.p.wait()
        m = [x for x in open('/tmp/lab.err').read().splitlines() if x.startswith('{')]
        return json.loads(m[-1]) if m else {}


class Unit:
    """unitd with the backend in its router."""
    n = 0

    def __init__(self, pair, mode, env=()):
        Unit.n += 1
        self.name = 'm%d' % Unit.n
        self.base = 15000 + 10 * (Unit.n % 9)
        self.env = {**os.environ, 'BASE': str(self.base)}
        r = subprocess.run(['./run-unit.sh', 'start', self.name, pair, mode] + list(env),
                           env=self.env, capture_output=True, text=True)
        if r.returncode:
            sys.exit(r.stdout + r.stderr)
        self.port = self.base + 2
        main = int(open('run/%s/pid' % self.name).read())
        for p in subprocess.run(['ps', '-o', 'pid=,args=', '--ppid', str(main)],
                                capture_output=True, text=True).stdout.splitlines():
            if 'router' in p:
                self.pid = int(p.split()[0])

    def stop(self):
        s = subprocess.run(['./run-unit.sh', 'stop', self.name], env=self.env,
                           capture_output=True, text=True).stdout
        out = {}
        for x in s.splitlines():
            if x.startswith('{'):
                out.update(json.loads(x))
        return out


def warm(srv, port=None, proto='--h3'):
    subprocess.run(['taskset', '-c', '2,3', 'bin/h2load', proto, '-n', '3000', '-c', '4', '-m', '16',
                    'https://127.0.0.1:%d/100' % (port or srv.port)], capture_output=True, timeout=60)


def bench(srv, size, args=None, dur='3', port=None, proto='--h3', cpus='2,3', expect=None):
    a = ['tools/bench.py', '--pid', str(srv.pid), '--cpus', cpus, *(['--expect-size', str(expect)] if expect is not None else []),
         '--', 'bin/h2load', proto,
         '-D', dur, '--warm-up-time', '1', '-t', '2'] + (args or LOADS[size]) \
        + ['https://127.0.0.1:%d/%s' % (port or srv.port, size)]
    r = subprocess.run(a, capture_output=True, text=True)
    try:
        return json.loads(r.stdout.splitlines()[-1])
    except (IndexError, ValueError):
        return {'ok': False, 'errors': [r.stdout[-300:] + r.stderr[-300:]]}


def rec(name, **k):
    with open('results/%s.jsonl' % name, 'a') as f:
        f.write(json.dumps(k) + '\n')
    d = k.get('r', k)
    print(k.get('v'), k.get('size', ''), {x: d.get(x) for x in
          ('ok', 'req_s', 'body_mb_s') if x in d}, (d.get('server') or {}).get('cpu_us_per_req'), (d.get('server') or {}).get('cpu_pct'), (d.get('lat_us') or {}).get('p99'),
          d.get('errors') or '', flush=True)


def backends(names, reps=3):
    for rep in range(reps):
        for n in names:
            v, env = n if isinstance(n, tuple) else (n, {})
            s = Lab(v, env)
            warm(s)
            for size in LOADS:
                rec('backends', v=v + ''.join(' %s=%s' % x for x in env.items()), rep=rep, size=size, r=bench(s, size))
            rec('backends_stats', v=v, env=env, rep=rep, stats=s.stop())


E0 = 'NXT_H3LAB_ENGINE_CPU=0'
MODES = {
    'engine bias0': ('engine', [E0]),
    'engine bias4': ('engine', [E0, 'NXT_H3LAB_BIAS=4']),
    'thread same cpu': ('thread', [E0, 'NXT_H3LAB_CPU=0']),
    'thread own cpu': ('thread', [E0, 'NXT_H3LAB_CPU=1']),
    'thread-local': ('thread-local', [E0, 'NXT_H3LAB_CPU=0']),
}


def hosts(pair, reps=1, modes=None):
    for rep in range(reps):
        for v in modes or MODES:
            mode, env = MODES[v]
            s = Unit(pair, mode, env)
            warm(s)
            for size in LOADS:
                rec('hosts', v=v, pair=pair, rep=rep, size=size, r=bench(s, size))
            rec('hosts_stats', v=v, pair=pair, rep=rep, stats=s.stop())


def tcp(pair, reps=1):
    # Static files over TLS by the same router: another job, only a scale.
    for rep in range(reps):
        s = Unit(pair, 'off', [E0])
        p = s.base + 1
        warm(s, p, '--h1')
        for size, c in (('100', '128'), ('10000', '128'), ('1000000', '16')):
            rec('tcp', v='h1 tls', rep=rep, size=size,
                r=bench(s, size, ['-c', c, '-m', '1'], port=p, proto='--h1'))
        s.stop()


def neighbours(pair, rep):
    # HTTP/1 latency of the same router engine while HTTP/3 works beside it.
    Y = 'NXT_H3LAB_YIELD=poll'
    loads = {'none': None,
             '1M full': ['-c', '4', '-m', '4', '1000000'],
             '1M half': ['-c', '4', '-m', '4', '--rps', '100', '1000000'],
             '100B full': ['-c', '8', '-m', '16', '100']}
    for v, mode, env in (('engine', 'engine', [E0, 'NXT_H3LAB_BIAS=4']),
                         ('engine budget1 poll', 'engine', [E0, 'NXT_H3LAB_BIAS=4', Y, 'NXT_H3LAB_BUDGET=1']),
                         ('thread same cpu', 'thread', [E0, 'NXT_H3LAB_CPU=0']),
                         ('thread own cpu', 'thread', [E0, 'NXT_H3LAB_CPU=1'])):
        s = Unit(pair, mode, env)
        warm(s)
        for name, a in loads.items():
            c = None
            if a:
                c = subprocess.Popen(['taskset', '-c', '2,3', 'bin/h2load', '--h3', '-D', '4', '--warm-up-time', '1', '-t', '2']
                                     + a[:-1] + ['https://127.0.0.1:%d/%s' % (s.port, a[-1])],
                                     stdout=subprocess.PIPE, text=True)
                time.sleep(1.3)
            r = subprocess.run(['taskset', '-c', '3', 'bin/h1probe', '-i', '2', '-t', '3', '127.0.0.1', str(s.base), '/100'],
                               capture_output=True, text=True)
            rate = None
            if c:
                m = re.search(r'([\d.]+) req/s', c.communicate()[0])
                rate = m and float(m.group(1))
            rec('neighbours', v=v, size=name, rep=rep, h3_req_s=rate, probe=r.stdout.strip() + r.stderr.strip())
            print('   ', rate, r.stdout.strip()[-300:], flush=True)
        s.stop()


def relayed(s, size, args, link, dur='5', seed=1):
    port[0] += 1
    r = subprocess.Popen(['taskset', '-c', '1', 'bin/udprelay', str(port[0]), str(s.port)] + link
                         + ['--seed', str(seed)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.3)
    b = bench(s, size, args, dur=dur, port=port[0])
    r.terminate()
    r.wait()
    return b


def link(names, rep):
    """The server behind a link of 20 ms RTT, 200 Mbit/s, 512 KB queue."""
    base = ['--delay-ms', '10', '--rate-mbit', '200', '--queue-kb', '512']
    cases = {
        # 50 clients, one small file at a time: loss is repaired by timers.
        '10K 1%': ('10000', ['-c', '50', '-m', '1'], base + ['--loss', '1']),
        # 10 clients, 1 MB files: the congestion controller decides.
        '1M 1%': ('1000000', ['-c', '10', '-m', '1'], base + ['--loss', '1']),
        '1M rebind': ('1000000', ['-c', '10', '-m', '1'], base + ['--rebind-ms', '1000']),
    }
    for v in names:
        s = Unit('ngtcp2-ossl35', *MODES[v]) if v in MODES else Lab(v)
        warm(s)
        for k, (size, a, l) in cases.items():
            b = relayed(s, size, a, l, seed=rep + 1)
            rec('link', v=v, size=k, rep=rep, r=b)
            print('      ', b.get('lat_us'), 'longest silence ms', b.get('longest_silence_ms'), flush=True)
        s.stop()


def memory(names):
    for v in names:
        s = Lab(v)
        warm(s)
        r = subprocess.run(['tools/h3idle', '--pid', str(s.pid), '--cpus', '2,3', '1000', '3',
                            'https://127.0.0.1:%d/100' % s.port], capture_output=True, text=True)
        rec('memory', v=v, out=r.stdout + r.stderr[-300:])
        print(v, r.stdout[-700:], flush=True)
        s.stop()


def handshakes(names, reps=3):
    for rep in range(reps):
        for v in names:
            s = Lab(v)
            warm(s)
            r = subprocess.run(['tools/bench.py', '--pid', str(s.pid), '--cpus', '2,3', '--', 'bin/h2load', '--h3', '-n', '400',
                                '-c', '400', '-m', '1', '-t', '2', 'https://127.0.0.1:%d/100' % s.port], capture_output=True, text=True)
            rec('handshakes', v=v, rep=rep, r=json.loads(r.stdout.splitlines()[-1]))
            s.stop()


if __name__ == '__main__':
    if sys.argv[1] == 'neighbours':
        neighbours('ngtcp2-ossl35', int(sys.argv[2]))
    if sys.argv[1] == 'link':
        link(sys.argv[2].split(','), int(sys.argv[3]))
    if sys.argv[1] == 'memory':
        memory(sys.argv[2].split(','))
    if sys.argv[1] == 'handshakes':
        handshakes(sys.argv[2].split(','))
    if sys.argv[1] == 'hosts':
        hosts(sys.argv[2], int(sys.argv[3]))
    if sys.argv[1] == 'tcp':
        tcp(sys.argv[2], int(sys.argv[3]))
    if sys.argv[1] == 'backends':
        backends(sys.argv[2].split(','), int(sys.argv[3]))
