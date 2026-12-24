#!/usr/bin/env python3
"""Checks jobs.php on a real Drupal site. For a test site only: it changes it.

    run.py UNITD DRUPAL_ROOT DIR [USER]

UNITD needs "schedules" (freeunit#452) and the PHP worker mode (freeunit#1178).
DIR is a new, empty directory for two servers with one site. Needs the module
fu_queue_test of benchmarks-drupal for nothing but a queue name, and no network.
"""
import atexit, http.client, json, os, signal, socket, subprocess, sys, time

UNITD, ROOT, DIR = sys.argv[1:4]
USER = sys.argv[4] if len(sys.argv) > 4 else None
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bad = 0


def ok(name, good, info=''):
    global bad
    bad += not good
    print('ok  ' if good else 'FAIL', name, '' if good else info, flush=True)


class Unix(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=20)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)


class Server:
    def __init__(self, n):
        self.n, self.d, self.port = n, f'{DIR}/{n}', 18100 + n
        os.makedirs(self.d + '/state')
        os.makedirs(self.d + '/tmp')
        os.chmod(DIR, 0o755)
        self.start()

    def start(self):
        d = self.d
        self.p = subprocess.Popen(
            [UNITD, '--no-daemon', '--control', f'unix:{d}/sock', '--pid', f'{d}/pid', '--log', f'{d}/log',
             '--statedir', f'{d}/state', '--tmpdir', f'{d}/tmp'], stderr=subprocess.DEVNULL)
        atexit.register(self.p.terminate)
        for _ in range(100):
            if os.path.exists(d + '/sock'):
                break
            time.sleep(.05)

    def api(self, method, path, body=None):
        c = Unix(self.d + '/sock')
        c.request(method, path, body)
        return json.loads(c.getresponse().read())

    def put(self, jobs, schedules=None, processes=1):
        app = {'type': 'php', 'root': HERE, 'script': 'jobs.php', 'worker': True,
               'options': {'admin': {'disable_functions': 'flush,fastcgi_finish_request,unit_finish_request'}}, 'processes': processes,
               'environment': {'DRUPAL_ROOT': ROOT, 'JOBS': json.dumps(jobs)}}
        if USER:
            app['user'] = USER
        conf = {'listeners': {f'127.0.0.1:{self.port}': {'pass': 'applications/jobs'}},
                'applications': {'jobs': app}, 'schedules': schedules or {}}
        r = self.api('PUT', '/config', json.dumps(conf))
        assert 'success' in r, r

    def get(self, path):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=60)
        c.request('GET', path)
        r = c.getresponse()
        return r.status, r.read().decode(errors='replace')

    def log(self):
        return open(self.d + '/log', errors='replace').read()

    def stop(self):
        self.p.send_signal(signal.SIGTERM)
        self.p.wait(30)


def php(code):
    return {'command': ['php:eval', code]}


def tree(pid):
    out = subprocess.run(['ps', '-eo', 'pid=,ppid=,rss=,stat='], capture_output=True, text=True).stdout
    rows = [line.split() for line in out.splitlines()]
    todo, found = [str(pid)], []
    while todo:
        x = todo.pop()
        for r in rows:
            if r[1] == x:
                found.append(r)
                todo.append(r[0])
    return found


def every(job, seconds=1, timeout=30):
    return {job: {'pass': 'applications/jobs', 'uri': '/' + job, 'interval': seconds, 'timeout': timeout}}


one = Server(1)
mark = f'{DIR}/mark'
open(mark, 'w').close()
os.chmod(mark, 0o666)
note = lambda text: f'file_put_contents("{mark}", "{text}\\n", FILE_APPEND);'
one.put({
    'cron': {'command': ['system:cron']},
    'queues': {'command': ['queue:list']},
    'fail': {'command': ['config:get', 'no.such']},
    'exit': php('exit(3);'),
    'fatal': php('no_such_function();'),
    'die': php('posix_kill(getmypid(), 9);'),
    'hang': {**php(f'exec("sleep 77 &"); sleep(60);'), 'timeout': 2},
    'behind': {**php('exec("sleep 78 >/dev/null 2>&1 &");'), 'timeout': 20},
    'big': php('echo str_repeat("x", 5000000);'),
    'flush': php('echo "a"; flush(); echo "b";'),
    'memory': php('ini_set("memory_limit", "60M"); str_repeat("x", 90000000);'),
    'runs': php('echo json_encode(array_map("reset", Drupal::keyValue("freeunit_jobs.runs")->getAll()));'),
    'static': php('static $n = 0; $GLOBALS["x"] = ($GLOBALS["x"] ?? 0) + 1; echo "x=" . $GLOBALS["x"];'),
})
t = time.time()
s, b = one.get('/cron')
ok('cron', s == 200 and 'Cron ran' in b, (s, b))
ok('Drush command', 'DatabaseQueue' in one.get('/queues')[1])
ok('the second run finds the classes of modules', [one.get('/cron')[0] for _ in range(3)] == [200] * 3, one.log()[-900:])
ok('nothing is left for the next run', all('x=1' in one.get('/static')[1] for _ in range(2)))
for job, status, text in (('fail', 500, 'exit code 1'), ('exit', 500, ''), ('fatal', 500, 'no_such_function'),
                          ('memory', 500, 'Allowed memory size'), ('die', 500, 'process died'), ('nojob', 404, 'unknown job')):
    s, b = one.get('/' + job)
    ok(f'{job}: {status} and a log line', s == status and text in one.log(), (s, b))
t = time.time()
s, b = one.get('/hang')
ok('time limit: 504 and a log line', s == 504 and 1.9 < time.time() - t < 3.5 and 'killed after 2 s' in one.log(), (s, b))
t = time.time()
s, b = one.get('/behind')
ok('a process left behind does not hold the job', s == 200 and time.time() - t < 3, (s, b, time.time() - t))
left = subprocess.run(['pgrep', '-f', '^sleep 7[78]'], capture_output=True, text=True).stdout
ok('and is ended', left == '', left)
s, b = one.get('/big')
ok('long output is cut', s == 200 and len(b) < 10000, (s, len(b)))
s, b = one.get('/flush')
ok('flush() does not break the answer', s == 200 and b.startswith('done') and 'ab' in b, (s, b))
ok('still works', one.get('/cron')[0] == 200)
last = json.loads(one.get('/runs')[1].split('\n', 1)[1])
ok('runs are recorded', last['cron']['code'] == 0 and last['cron']['finished'] >= last['cron']['started']
   and last['fail']['code'] == 1 and last['memory']['code'] == 255, last)
ok('a killed run has no end', last['hang']['finished'] is None and last['die']['finished'] is None, last)

n0 = tree(one.p.pid)
rss = lambda rows: max(int(r[2]) for r in rows)
for _ in range(150):
    one.get('/queues')
n1 = tree(one.p.pid)
for _ in range(150):
    one.get('/queues')
n2 = tree(one.p.pid)
ok('300 runs: no process is left', len(n0) == len(n2) and not any('Z' in r[3] for r in n2), (n0, n2))
ok(f'and memory is flat ({rss(n1) // 1024} to {rss(n2) // 1024} MB)', rss(n2) < rss(n1) + 1024)

# A restart of the application and a stop of the server while a job runs.
one.put({'long': php(note('begin') + 'sleep(3);' + note('end'))}, every('long'))
time.sleep(2.2)
one.api('GET', '/control/applications/jobs/restart')
time.sleep(3)
lines = open(mark).read().split()
ok('restart of the application: the job ends', lines[:2] == ['begin', 'end'], lines)
time.sleep(1)
one.stop()
time.sleep(.3)
lines = open(mark).read().split()
ok('stop of the server: the job ends', lines.count('begin') == lines.count('end') >= 2, lines)
one.start()
time.sleep(1.8)
ok('schedules go on after a start', open(mark).read().split().count('begin') > lines.count('begin'))
one.put({'x': php('1;')})
time.sleep(3)

# Two servers, one database.
two = Server(2)
open(mark, 'w').close()
job = {'tick': {**php('file_put_contents("%s", intdiv(time(), 2) . "\\n", FILE_APPEND);' % mark), 'once_per': 2}}
one.put(job, every('tick', 2))
time.sleep(.6)
two.put(job, every('tick', 2))
time.sleep(17)
one.put(job)
two.put(job)
time.sleep(.5)
slots = open(mark).read().split()
ok(f'two servers, {len(slots)} runs: one in each interval', len(slots) >= 7 and len(set(slots)) == len(slots), slots)
ok('a skipped run is logged', 'skipped, already started' in one.log() + two.log())
for s in (one, two):
    s.stop()
alerts = [x for s in (one, two) for x in s.log().splitlines() if 'signal 11' in x]
print(f'{len(alerts)} application processes crashed at a stop (libunit defect, see README)')
print('FAILED' if bad else 'all passed')
sys.exit(bad > 0)
