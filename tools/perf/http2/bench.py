# bench.py WORK OUT ROUNDS SECS CONNS BUILT, started by run.sh
#
# Every round starts each build anew, in turning order.  "before2" is the same
# program as "before", and "after2" as "after": the difference is the noise.
# BUILT is a text for the report: the commits and the change in the build.

import ctypes
import json
import os
import platform
import re
import shutil
import signal
import socket
import statistics
import struct
import subprocess
import sys
import time

WORK, OUT = sys.argv[1:3]
ROUNDS, SECS, CONNS = map(int, sys.argv[3:6])
BUILT = sys.argv[6]

BUILDS = {
    'before': 'before',
    'before2': 'before',
    'after': 'after',
    'after2': 'after',
}
SIZES = {'empty': None, 'small': 612, 'big': 100000}
H1_BUILDS = ('before', 'before2', 'after')
H2_BUILDS = ('after', 'after2')
PROTOS = {
    'h1': ('http', ['--h1']),
    'tls-h1': ('https', ['--h1']),
    'h2-16': ('https', ['-m16']),
    'h2-1': ('https', ['-m1']),
}


# CPUs: the server gets CPU 0, the load gets CPUs of other cores.


def cpu_sets():
    allowed = sorted(os.sched_getaffinity(0))
    server = allowed[0]
    path = f'/sys/devices/system/cpu/cpu{server}/topology/thread_siblings_list'
    siblings = {server}

    try:
        with open(path, encoding='ascii') as f:
            for part in f.read().strip().split(','):
                first, _, last = part.partition('-')
                siblings |= set(range(int(first), int(last or first) + 1))
    except OSError:
        pass

    load = [cpu for cpu in allowed if cpu not in siblings]

    if not load:
        sys.exit('at least two cores are needed')

    return {server}, set(load)


# Hardware counters of all threads of the router, without the perf tool.

libc = ctypes.CDLL(None, use_errno=True)
PERF_EVENT_OPEN = {'x86_64': 298, 'aarch64': 241}.get(platform.machine())
COUNTERS = {'cycles': 0, 'instructions': 1}


def perf_open(tid, config, exclude_kernel):
    if PERF_EVENT_OPEN is None:
        return -1

    flags = 1 << 6  # exclude_hv

    if exclude_kernel:
        flags |= 1 << 5

    attr = struct.pack('=IIQQQQQ', 0, 112, config, 0, 0, 3, flags)
    attr += bytes(112 - len(attr))

    return libc.syscall(
        PERF_EVENT_OPEN,
        attr,
        tid,
        -1,
        -1,
        ctypes.c_ulong(8),  # PERF_FLAG_FD_CLOEXEC
    )


class Counters:
    def __init__(self, pid):
        self.fds = {}
        self.scope = 'none'
        tids = [int(t) for t in os.listdir(f'/proc/{pid}/task')]

        for exclude_kernel, scope in (0, 'user+kernel'), (1, 'user'):
            fds = {
                name: [perf_open(t, config, exclude_kernel) for t in tids]
                for name, config in COUNTERS.items()
            }

            if all(fd >= 0 for group in fds.values() for fd in group):
                self.fds = fds
                self.scope = scope
                return

            for group in fds.values():
                for fd in group:
                    if fd >= 0:
                        os.close(fd)

    def read(self):
        values = {}

        for name, fds in self.fds.items():
            total = 0
            for fd in fds:
                value, enabled, running = struct.unpack('=QQQ', os.read(fd, 24))
                # The kernel shares the counters when others use them too.
                total += value * enabled / running if running else 0
            values[name] = total

        return values

    def close(self):
        for fds in self.fds.values():
            for fd in fds:
                os.close(fd)


def cpu_ns(pid):
    total = 0

    try:
        for tid in os.listdir(f'/proc/{pid}/task'):
            path = f'/proc/{pid}/task/{tid}/schedstat'
            with open(path, encoding='ascii') as f:
                total += int(f.read().split()[0])
    except OSError:
        total = 0

    if total == 0:
        with open(f'/proc/{pid}/stat', encoding='utf-8') as f:
            fields = f.read().rsplit(')', 1)[1].split()
        ticks = int(fields[11]) + int(fields[12])
        total = ticks * 1000000000 // os.sysconf('SC_CLK_TCK')

    return total


def children(pid):
    path = f'/proc/{pid}/task/{pid}/children'

    try:
        with open(path, encoding='ascii') as f:
            return [int(p) for p in f.read().split()]
    except OSError:
        pass

    found = []

    for entry in os.listdir('/proc'):
        if entry.isdigit():
            try:
                with open(f'/proc/{entry}/stat', encoding='utf-8') as f:
                    ppid = int(f.read().rsplit(')', 1)[1].split()[1])
            except OSError:
                continue
            if ppid == pid:
                found.append(int(entry))

    return found


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Unit:
    def __init__(self, build, cpus):
        self.dir = f'{WORK}/state'
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(f'{self.dir}/state')
        self.control = f'{self.dir}/control.sock'
        self.port = {'http': free_port(), 'https': free_port()}

        self.proc = subprocess.Popen(
            [
                f'{WORK}/{build}/build/sbin/unitd',
                '--no-daemon',
                '--control',
                f'unix:{self.control}',
                '--modulesdir',
                f'{WORK}/{build}/build/lib/unit/modules',
                '--statedir',
                f'{self.dir}/state',
                '--tmpdir',
                self.dir,
                '--pid',
                f'{self.dir}/unit.pid',
                '--log',
                f'{self.dir}/unit.log',
            ],
            stderr=subprocess.DEVNULL,
            preexec_fn=lambda: os.sched_setaffinity(0, cpus),
        )

        for _ in range(200):
            if os.path.exists(self.control):
                break
            time.sleep(0.05)
        else:
            sys.exit(f'{build}: no control socket')

        with open(f'{WORK}/cert.pem', encoding='ascii') as f:
            self.put('/certificates/bench', f.read())

        tls = {'certificate': 'bench'}
        if build == 'after':
            tls['http2'] = True

        self.put(
            '/config',
            json.dumps(
                {
                    'listeners': {
                        f'127.0.0.1:{self.port["http"]}': {'pass': 'routes'},
                        f'127.0.0.1:{self.port["https"]}': {
                            'pass': 'routes',
                            'tls': tls,
                        },
                    },
                    'routes': [
                        {
                            'match': {'uri': '/empty'},
                            'action': {'return': 200},
                        },
                        {'action': {'share': f'{WORK}/www$uri'}},
                    ],
                    'settings': {'listen_threads': 1},
                }
            ),
        )

        for pid in children(self.proc.pid):
            with open(f'/proc/{pid}/cmdline', 'rb') as f:
                if b'router' in f.read():
                    self.router = pid
                    break
        else:
            sys.exit(f'{build}: no router process')

    def put(self, path, body):
        body = body.encode()
        head = (
            f'PUT {path} HTTP/1.1\r\nHost: localhost\r\n'
            f'Connection: close\r\nContent-Length: {len(body)}\r\n\r\n'
        )

        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(self.control)
            sock.sendall(head.encode() + body)
            answer = b''
            while part := sock.recv(65536):
                answer += part

        if b'success' not in answer:
            sys.exit(f'PUT {path}: {answer.decode()}')

    def stop(self):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


def measure(unit, proto, size, cpus):
    scheme, args = PROTOS[proto]
    url = f'{scheme}://127.0.0.1:{unit.port[scheme]}/{size}'
    counters = Counters(unit.router)

    before = counters.read()
    cpu = cpu_ns(unit.router)
    start = time.monotonic()

    out = subprocess.run(
        ['h2load', '-t1', f'-c{CONNS}', f'-D{SECS}', *args, url],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
        timeout=SECS + 60,
        preexec_fn=lambda: os.sched_setaffinity(0, cpus),
    ).stdout

    wall = time.monotonic() - start
    cpu = cpu_ns(unit.router) - cpu
    after = counters.read()
    counters.close()

    counts = re.search(
        r'(\d+) succeeded, (\d+) failed, (\d+) errored, (\d+) timeout', out
    )
    codes = re.search(r'status codes: (\d+) 2xx', out)

    if counts is None or codes is None:
        sys.exit(f'{proto} {size}: h2load said:\n{out}')

    done, *bad = map(int, counts.groups())

    # An unfinished request at the end of the time has a status, too.
    if any(bad) or done == 0 or int(codes[1]) < done:
        sys.exit(f'{proto} {size}: failed requests:\n{out}')

    want = 'h2' if proto.startswith('h2') else 'http/1.1'

    if scheme == 'https' and f'Application protocol: {want}' not in out:
        sys.exit(f'{proto}: not {want}:\n{out}')

    row = {
        'rps': done / wall,
        'us': cpu / done / 1000,
        'busy': cpu / wall / 1e7,
        'scope': counters.scope,
    }
    row.update({k: (after[k] - before[k]) / done for k in after})

    return row


KEYS = ('us', 'instructions', 'cycles')


def med(rows, key):
    return statistics.median(row[key] for row in rows)


def delta(new, old, key):
    """The median of the differences inside the rounds, and their range."""
    diffs = [(n[key] / o[key] - 1) * 100 for n, o in zip(new, old)]
    return (
        f'{statistics.median(diffs):+.1f}% '
        f'({min(diffs):+.1f}..{max(diffs):+.1f})'
    )


def report(data, info):
    lines = [
        '# HTTP/1 before and after the split, and HTTP/2',
        '',
        *(f'- {k}: {v}' for k, v in info.items()),
        '',
        'Router CPU per request. "busy" is how much of its CPU the router',
        'used; far below 100% means that the load was the limit, not the',
        'server.',
        '',
        '| protocol | response | build | CPU us | instructions | cycles '
        '| requests/s | busy % |',
        '|---|---|---|---|---|---|---|---|',
    ]

    for (proto, size), builds in data.items():
        for name, rows in builds.items():
            hw = [
                f'{med(rows, k):.0f}' if k in rows[0] else '-'
                for k in ('instructions', 'cycles')
            ]
            lines.append(
                f'| {proto} | {size} | {name} | {med(rows, "us"):.2f} '
                f'| {hw[0]} | {hw[1]} | {med(rows, "rps"):.0f} '
                f'| {med(rows, "busy"):.0f} |'
            )

    lines += [
        '',
        'HTTP/1, differences inside the rounds: median (lowest..highest).',
        'The noise is "before2" against "before", the same program.',
        '',
        '| protocol | response | value | noise | after against before |',
        '|---|---|---|---|---|',
    ]

    for (proto, size), builds in data.items():
        if 'before' not in builds:
            continue
        for key in KEYS:
            if key in builds['before'][0]:
                noise = delta(builds['before2'], builds['before'], key)
                change = delta(builds['after'], builds['before'], key)
                lines.append(
                    f'| {proto} | {size} | {key} | {noise} | {change} |'
                )

    return '\n'.join(lines) + '\n'


def report_h2(data):
    lines = [
        '',
        'HTTP/2 against HTTP/1.1 over TLS, in the "after" build.  The noise is',
        '"after2" against "after", the same program.',
        '',
        '| protocol | response | value | noise | against tls-h1 |',
        '|---|---|---|---|---|',
    ]

    for (proto, size), builds in data.items():
        if not proto.startswith('h2'):
            continue
        h1 = data['tls-h1', size]['after']
        for key in KEYS:
            if key in h1[0]:
                noise = delta(builds['after2'], builds['after'], key)
                change = delta(builds['after'], h1, key)
                lines.append(
                    f'| {proto} | {size} | {key} | {noise} | {change} |'
                )

    return '\n'.join(lines) + '\n'


def main():
    server_cpus, load_cpus = cpu_sets()

    subprocess.run(
        'openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost '
        '-keyout key.pem -out crt.pem && cat crt.pem key.pem > cert.pem',
        shell=True,
        check=True,
        cwd=WORK,
        stderr=subprocess.DEVNULL,
    )

    os.makedirs(f'{WORK}/www', exist_ok=True)
    for name, size in SIZES.items():
        if size:
            with open(f'{WORK}/www/{name}', 'wb') as f:
                f.write(os.urandom(size))

    data = {}

    for number in range(ROUNDS):
        names = list(BUILDS)
        turn = number % len(names)

        for name in names[turn:] + names[:turn]:
            unit = Unit(BUILDS[name], server_cpus)
            try:
                for proto in PROTOS:
                    h2 = proto.startswith('h2')
                    if name not in (H2_BUILDS if h2 else H1_BUILDS):
                        continue
                    for size in SIZES:
                        row = measure(unit, proto, size, load_cpus)
                        builds = data.setdefault((proto, size), {})
                        builds.setdefault(name, []).append(row)
            finally:
                unit.stop()

        print(f'round {number + 1} of {ROUNDS} done', flush=True)

        # Written after every round, so a stopped run leaves its numbers.
        first = next(iter(data.values()))['before'][0]
        info = {
            'built': BUILT,
            'machine': f'{platform.machine()}, kernel {platform.release()}',
            'CPUs': f'server {server_cpus}, load {load_cpus}',
            'rounds': f'{number + 1} of {ROUNDS}, {SECS} s, '
            f'{CONNS} connections',
            'hardware counters': first['scope'],
        }

        # The same order as in PROTOS, whichever build was first.
        data = {
            (p, s): {
                n: data[p, s][n] for n in BUILDS if n in data[p, s]
            }
            for p in PROTOS
            for s in SIZES
        }

        with open(f'{OUT}/report.md', 'w', encoding='utf-8') as f:
            f.write(report(data, info) + report_h2(data))

        with open(f'{OUT}/rows.json', 'w', encoding='utf-8') as f:
            rows = {f'{p} {s}': builds for (p, s), builds in data.items()}
            json.dump({'info': info, 'rows': rows}, f)


# run.sh stops us with SIGTERM; "finally" must stop unitd then, too.
signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
main()
