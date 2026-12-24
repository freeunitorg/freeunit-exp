#!/usr/bin/env python3
"""Runs the workers on a real FreeUnit and compares them with classic mode.

    UNITD=<unitd> MODULES=<directory of php.unit.so> \
        python3 test/server.py [<directory made by apps.sh>]

It needs PHP on the command line with the extension curl, and a FreeUnit with
the PHP worker mode.  Without a directory it tests only the demo application.

With DATABASES it tests instead what requests leave in database connections.
The databases must be empty ones for this test: it cuts all connections of the
user.  The value is one or more URLs with a space between them:

    pgsql://user:password@127.0.0.1:5432/name?serverVersion=16
    mysql://user:password@127.0.0.1:3306/name?serverVersion=10.11.14-MariaDB
"""

import concurrent.futures
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = [os.environ.get('PHP', 'php'), HERE + '/../bin/fu-worker']
PORT = 18080
REQUESTS = int(os.environ.get('REQUESTS', 3000))
VISITORS = 8
# Low, so that every process is replaced during the load.
LIMIT = max(REQUESTS // 15, 1)

failed = 0
tmp = tempfile.mkdtemp(prefix='fu-worker-')
ports = {}
config = {'listeners': {}, 'applications': {}, 'routes': {}}


def report(ok, text):
    global failed
    failed += not ok
    print('ok    ' if ok else 'FAILED', text, flush=True)


def add(name, app, routes=None):
    """Adds an application on a port of its own."""
    app = {**app, 'environment': {**app.get('environment', {})}}
    if os.geteuid() == 0:
        app['user'] = 'root'
    ports[name] = PORT + len(ports)
    config['applications'][name] = app
    target = f'applications/{name}'
    if routes:
        text = json.dumps(routes).replace('applications/worker', target)
        text = text.replace('applications/classic', target)
        config['routes'][name] = json.loads(text)
        target = f'routes/{name}'
    config['listeners'][f'127.0.0.1:{ports[name]}'] = {'pass': target}


class Unix(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(tmp + '/control')


def control(method, path, body=None):
    c = Unix('localhost')
    c.request(method, path, body)
    r = c.getresponse()
    return r.status, r.read().decode()


class Visitor:
    """A client with cookies that follows redirects."""

    def __init__(self, name):
        self.conn = http.client.HTTPConnection('127.0.0.1', ports[name],
                                               timeout=60)
        self.cookies = {}
        self.moved = 0

    def get(self, path):
        for _ in range(10):
            cookie = '; '.join(f'{k}={v}' for k, v in self.cookies.items())
            self.conn.request('GET', path, headers={'Cookie': cookie})
            r = self.conn.getresponse()
            body = r.read().decode()
            for line in r.headers.get_all('Set-Cookie') or []:
                k, v = line.split(';')[0].split('=', 1)
                self.cookies[k] = v
            if r.status != 307:
                break
            self.moved += 1
        return r.status, body


def database(url, persistent):
    """The settings of one database for all three frameworks."""
    u = urllib.parse.urlsplit(url)
    pg = u.scheme == 'pgsql'
    return {
        'DATABASE_URL': url,
        'DB_CONNECTION': u.scheme,
        'DB_URL': url.split('?')[0],
        'DB_PERSISTENT': str(int(persistent)),
        'database.default.DBDriver': 'Postgre' if pg else 'MySQLi',
        'database.default.hostname': u.hostname,
        'database.default.port': str(u.port or (5432 if pg else 3306)),
        'database.default.username': u.username,
        'database.default.password': u.password,
        'database.default.database': u.path[1:],
        'database.default.charset': 'utf8' if pg else 'utf8mb4',
        'database.default.DBCollat': '' if pg else 'utf8mb4_general_ci',
        'database.default.pConnect': str(persistent).lower(),
    }


def check(classic, worker, requests, audit=None, ignore=None):
    cmd = TOOL + ['check'] + [f'http://127.0.0.1:{ports[n]}'
                              for n in (classic, worker)] + [requests]
    # CodeIgniter prints the time and the memory of each page.
    cmd.append(f'--ignore=~Page rendered in .*{ignore or ""}~')
    if audit:
        cmd.append(f'--audit={audit}')
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def processes(name):
    """PID and private memory in KB of each process of an application."""
    found = {}
    for pid in filter(str.isdigit, os.listdir('/proc')):
        try:
            if os.getsid(int(pid)) != unitd.pid:
                continue
            with open(f'/proc/{pid}/cmdline') as f:
                if f'"{name}" application' not in f.read():
                    continue
            with open(f'/proc/{pid}/smaps_rollup') as f:
                found[int(pid)] = sum(map(int, re.findall(
                    r'^Private_\w+:\s+(\d+)', f.read(), re.M)))
        except OSError:
            pass
    return found


def visit(name, path, number, count):
    """One signed-in visitor: every answer must be for this one."""
    v = Visitor(name)
    user = f'user{number}'
    wrong = []
    clean = None
    for n in range(1, count + 1):
        status, body = v.get(f'{path}?user={user}' if n == 1 else path)
        try:
            lines = [json.loads(x) for x in body.splitlines()]
            data = {k: x for line in reversed(lines) for k, x in line.items()}
        except ValueError:
            data = {}
        seen = [data.get('session', data.get('user')), data.get('visits')]
        if status != 200 or seen != [user, n]:
            wrong.append(f'request {n} of {user}: {status} {seen}')
        elif n > 1:
            # The first request changed the zone, no later one may see it.
            state = [data[k] for k in ('zone', 'pi', 'locale')]
            clean = clean or state
            if state != clean or state[0] == 'Asia/Tokyo':
                wrong.append(f'request {n} of {user}: {state}')
    return wrong


def load(name, path):
    before = set(processes(name))
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(VISITORS) as pool:
        wrong = sum(pool.map(lambda i: visit(name, path, i,
                                             REQUESTS // VISITORS),
                             range(VISITORS)), [])
    rate = REQUESTS / (time.time() - start)
    new = len(set(processes(name)) - before)
    report(not wrong and new > 0,
           f'{name}: load, {REQUESTS} requests of {VISITORS} visitors, '
           f'{len(wrong)} wrong, {rate:.0f} a second, '
           f'{new} of 4 processes are new')
    for line in wrong[:5]:
        print('       ', line)


def memory(name, path):
    """Private memory of one process, without the first requests."""
    v = Visitor(name)
    sizes = []
    for n in range(REQUESTS):
        # A new visitor now and then: another session, another cookie.
        if n % 100 == 0:
            v.cookies = {}
        v.get(path)
        if n % (REQUESTS // 6) == REQUESTS // 6 - 1:
            sizes.append(processes(name))
    pids = {pid for s in sizes for pid in s}
    kb = [sum(s.values()) for s in sizes]
    report(len(pids) == 1 and kb[-1] - kb[1] < 1024,
           f'{name}: memory of one process, KB after each '
           f'{REQUESTS // 6} requests: {kb}')


def reload(name, path, file, old, new):
    """An edit must be in the next answer; the file is put back."""
    v = Visitor(name)
    with open(file) as f:
        text = f.read()
    assert old in text, file
    times = []
    good = True
    try:
        for want in (new, old) * 5:
            v.get(path)
            with open(file, 'w') as f:
                f.write(text.replace(old, want))
            start = time.time()
            body = v.get(path)[1]
            times.append((time.time() - start) * 1000)
            good = good and want in body
    finally:
        with open(file, 'w') as f:
            f.write(text)
    report(good and v.moved >= 10,
           f'{name}: {os.path.basename(file)}, 10 edits, each in the next '
           f'answer, median {sorted(times)[5]:.0f} ms')


demo = {'type': 'php', 'root': HERE + '/demo', 'limits': {'timeout': 60}}
worker = {**demo, 'worker': True}
add('demo-classic', {**demo, 'script': 'index.php'})
add('demo-naive', {**worker, 'script': 'naive.php',
                   'environment': {'FU_AUDIT': tmp + '/naive.log'}})
add('demo-full', {**worker, 'script': 'full.php',
                  'environment': {'FU_AUDIT': tmp + '/full.log'}})
add('demo-load', {**worker, 'script': 'full.php', 'processes': 4,
                  'environment': {'FU_REQUESTS': str(LIMIT // 10 or 1)}})
add('demo-memory', {**worker, 'script': 'full.php'})

apps = sys.argv[1] if len(sys.argv) > 1 else None
names = sorted(os.listdir(apps)) if apps else []
# The loops of the frameworks have limits of their own.
own_limits = {'FRANKENPHP_LOOP_MAX': '0', 'MAX_REQUESTS': '1000000'}
dev = {'symfony': {'APP_ENV': 'dev', 'APP_DEBUG': '1'}, 'laravel': {},
       'codeigniter': {}}

databases = {url.split(':')[0]: url
             for url in os.environ.get('DATABASES', '').split()}

for name in names:
    with open(f'{apps}/{name}/unit.json') as f:
        made = json.load(f)
    php = made['applications']['worker']
    routes = made['routes']['worker']
    for kind, url in databases.items():
        add(f'{name}-{kind}-classic', {
            **made['applications']['classic'],
            'environment': database(url, False)}, made['routes']['classic'])
        for keep in '', '-persistent':
            add(f'{name}-{kind}{keep}-worker', {
                **php, 'processes': 1,
                'environment': database(url, bool(keep))}, routes)
    if databases:
        continue
    env = {**own_limits}
    add(f'{name}-classic', made['applications']['classic'],
        made['routes']['classic'])
    add(f'{name}-worker', {**php, 'processes': 1}, routes)
    add(f'{name}-load', {**php, 'processes': 4, 'environment': env,
                         'limits': {'timeout': 60, 'requests': LIMIT}},
        routes)
    add(f'{name}-memory', {**php, 'processes': 1, 'environment': env,
                           'limits': {'timeout': 60}}, routes)
    add(f'{name}-reload', {**php, 'processes': 1, 'environment': {
        'FU_WORKER_DEV': '1', **dev[name]}}, routes)


def test_all():
    code, text = check('demo-classic', 'demo-naive',
                       HERE + '/demo/requests.txt', tmp + '/naive.log')
    places = ['Cart::$items', 'Cart::$user', 'hits() static $n',
              'global $title', 'ini precision', 'time zone', 'locale',
              'directory']
    missing = [p for p in places if f'  {p}: ' not in text]
    report(code == 1 and not missing,
           f'demo-naive: check refuses it, the audit misses {missing}')
    code, text = check('demo-classic', 'demo-full',
                       HERE + '/demo/requests.txt', tmp + '/full.log')
    report(code == 0 and '\n0 places' in text, f'demo-full: {text.strip()}')
    load('demo-load', '/')
    memory('demo-memory', '/')

    for name in names:
        code, text = check(f'{name}-classic', f'{name}-worker',
                           HERE + '/apps/requests.txt')
        report(code == 0, f'{name}: {text.strip()}')
        load(f'{name}-load', '/state')
        memory(f'{name}-memory', '/state')

    if 'codeigniter' in names:
        root = apps + '/codeigniter/app'
        reload('codeigniter-reload', '/page', root + '/Views/page.php',
               'Hello', 'Welcome')
        reload('codeigniter-reload', '/page',
               root + '/Controllers/Probe.php', 'nobody', 'somebody')
    if 'laravel' in names:
        reload('laravel-reload', '/page', apps + '/laravel/routes/web.php',
               'nobody', 'somebody')
    if 'symfony' in names:
        root = apps + '/symfony'
        reload('symfony-reload', '/page', root + '/templates/page.html.twig',
               'version 1', 'version 2')
        reload('symfony-reload', '/page',
               root + '/src/Controller/ProbeController.php',
               'nobody', 'somebody')
        reload('symfony-reload', '/state', root + '/src/AppBundle.php',
               'Berlin', 'Paris')


def recovers(name, worker, path):
    """The database cuts all connections: at most one error may follow."""
    v = Visitor(worker)
    before = v.get(path)[0]
    Visitor(name + '-classic').get('/db/cut')
    after = [v.get(path)[0] for _ in range(4)]
    report([before] + after[1:] == [200] * 4 and after[0] in (200, 500),
           f'{worker}: {path} is {before}, after a cut {after}')


def test_databases():
    with open(HERE + '/apps/database.txt') as f:
        lines = f.readlines()
    # Persistent connections keep all but the transaction, in both modes.
    kept = tmp + '/persistent.txt'
    with open(kept, 'w') as f:
        f.writelines(line for line in lines if not re.search(
            '/(settings|temporary|lock|cut)$', line))
    for name in names:
        for kind in databases:
            name_kind = f'{name}-{kind}'
            for keep, file in (('', HERE + '/apps/database.txt'),
                               ('-persistent', kept)):
                worker = f'{name_kind}{keep}-worker'
                # MySQL forgets the mode that the framework sets once, when
                # PHP takes a persistent connection again; so in classic mode.
                code, text = check(name_kind + '-classic', worker, file,
                                   ignore=keep and '|"mode":"[^"]*"')
                report(code == 0, f'{worker}: {text.strip()}')
                recovers(name_kind, worker, '/db/state')
            if name == 'symfony':
                recovers(name_kind, name_kind + '-worker', '/db/held')


os.mkdir(tmp + '/state')
unitd = subprocess.Popen([
    os.environ['UNITD'], '--no-daemon', '--control', f'unix:{tmp}/control',
    '--pid', tmp + '/pid', '--log', tmp + '/log', '--statedir',
    tmp + '/state', '--modulesdir', os.environ['MODULES']],
    start_new_session=True)
try:
    for _ in range(50):
        if os.path.exists(tmp + '/control'):
            break
        time.sleep(0.1)
    status, text = control('PUT', '/config', json.dumps(config))
    if status != 200:
        sys.exit(text)

    if databases:
        test_databases()
    else:
        test_all()
    with open(tmp + '/log') as f:
        errors = [line for line in f
                  if '[alert]' in line or 'cannot close a database' in line]
    report(not errors, f'log: {len(errors)} errors {errors[:3]}')
finally:
    unitd.terminate()
    try:
        unitd.wait(20)
    except subprocess.TimeoutExpired:
        os.killpg(unitd.pid, signal.SIGKILL)
        report(False, 'unitd did not exit after SIGTERM')

print(f'{failed} failed, the log is {tmp}/log' if failed else 'all passed')
sys.exit(failed > 0)
