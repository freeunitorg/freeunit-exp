#!/usr/bin/env python3
"""app.py check|asan|load [REPS]: a PHP application behind HTTP/3 in unitd.

  check  curl over HTTP/3: fields, bodies both ways, files, a proxy, aborts
  asan   the same with AddressSanitizer
  load   HTTP/3, HTTP/2 and HTTP/1.1 from the same configuration; appends to
         results/app.jsonl

Build before: UB=ubapp ./build-unit.sh ngtcp2 ossl35 (and with ASAN=1).
"""
import hashlib, json, os, re, signal, subprocess, sys, time
os.environ['UB'] = 'ubapp'
from measure import Unit, bench, rec

fails = []


def ok(name, cond, info=''):
    print(('ok    ' if cond else 'FAIL  ') + name, '' if cond else str(info)[:300], flush=True)
    if not cond:
        fails.append(name)


def curl(url, *a, inp=None):
    """Returns the status, the fields and the body; status 0: no answer."""
    p = subprocess.run(['tools/c3', '-D', '/tmp/c3.h', '-w', '%{stderr}%{http_code} %{exitcode}', *a, url],
                       input=inp, capture_output=True)
    code, err = (int(x) for x in p.stderr.split()[-2:])
    return code, open('/tmp/c3.h', 'rb').read().decode(), p.stdout, err


def big(n):
    s = b''.join(b'%x' % i + b'.' * (1024 - len(b'%x' % i)) for i in range((n + 1023) // 1024))
    return s[:n]


def check(pair='ngtcp2-ossl35'):
    os.environ['THREADS'] = '2'
    os.environ['ASAN_OPTIONS'] = 'detect_leaks=1'
    if 'asan' in pair:
        os.environ['PHP_INI_SCAN_DIR'] = ''     # opcache does not load under ASan
    s = Unit(pair, 'engine', ['NXT_H3LAB_WORKERS=2', 'NXT_H3LAB_STEER=bpf', 'LAB_IDLE_MS=3000'])
    u = 'https://127.0.0.1:%d' % s.port
    php = u + '/index.php'

    c, h, b, e = curl(php + '?do=info&x=1', '-b', 'a=1; b=2', '-H', 'X-Test: t')
    d = json.loads(b or b'{}')
    ok('request fields', c == 200 and d['protocol'] == 'HTTP/3.0' and d['https'] == 'on' and d['cookies'] == {'a': '1', 'b': '2'}
       and d['host'] == '127.0.0.1:%d' % s.port and d['test'] == 't' and d['addr'] == '127.0.0.1', b)
    ok('response fields', h.startswith('HTTP/3 200') and h.count('x-two:') == 2 and 'connection' not in h.lower(), h)
    c, h, b, e = curl(php + '?do=info', '-d', 'k=v&l=w')
    ok('POST form', json.loads(b)['post'] == {'k': 'v', 'l': 'w'}, b)

    for n in (0, 1, 16384, 300000, 5000000, 40000000):
        x = big(n)
        for v, a in (('', []), (', no length', ['-H', 'Content-Length:'])):
            if n == 40000000 and v:
                continue
            c, h, b, e = curl(php + '?do=hash', '-X', 'POST', '-H', 'Expect:', '--data-binary', '@-', *a, inp=x)
            ok('body to PHP, %d bytes%s' % (n, v), b == b'%d %s\n' % (n, hashlib.md5(x).hexdigest().encode()), (c, e, b))
    for n in (0, 1, 16384, 16385, 1000000, 30000000):
        c, h, b, e = curl(php + '?do=big&n=%d' % n)
        ok('answer of PHP, %d bytes' % n, c == 200 and b == big(n), (c, e, len(b)))

    c, h, b, e = curl(php + '?do=slow')
    ok('answer in parts', b == b''.join(b'part %d\n' % i for i in range(5)), (c, e, b))
    c, h, b, e = curl(php, '-I')
    ok('HEAD', c == 200 and b.count(b'HTTP/3 200') == 1 and e == 0, (c, e, b))
    c, h, b, e = curl(u + '/return')
    ok('204 from a route', (c, b, e) == (204, b'', 0), (c, b, e))
    c, h, b, e = curl(u + '/deny')
    ok('403 by the client address', c == 403, c)
    c, h, b, e = curl(u + '/none')
    ok('404', c == 404, c)
    c, h, b, e = curl(php + '?do=exit')
    ok('503 of PHP', c == 503, c)
    c, h, b, e = curl(u + '/10485760')
    ok('file, 10 MB', c == 200 and b == b'x' * 10485760, (c, e, len(b)))
    c, h, b, e = curl(u + '/1000000', '-r', '10-19')
    ok('a part of a file', c in (200, 206) and e == 0, (c, len(b)))
    x = big(200000)
    c, h, b, e = curl(u + '/proxy/a?do=hash', '-X', 'POST', '--data-binary', '@-', inp=x)
    ok('through the proxy', b == b'200000 %s\n' % hashlib.md5(x).hexdigest().encode(), (c, e, b))
    c, h, b, e = curl(php + '?do=ignore', '-X', 'POST', '-H', 'Expect:', '--data-binary', '@-', inp=big(3000000))
    ok('a body that PHP ignores', c == 200 and b == b'ignored\n', (c, e, b))
    c, h, b, e = curl(php + '?do=hash', '-X', 'POST', '-H', 'Expect:', '--data-binary', '@-', inp=b'x' * 70000000)
    ok('413 for 70 MB', c == 413, (c, e, b))
    c, h, b, e = curl(u + '/', '-H', 'X-Big: ' + 'x' * 40000)
    ok('431 for large fields', c == 431, (c, e))

    for n in (5, 50):
        c, h, b, e = curl(php + '?do=hash', '-X', 'POST', '-H', 'Content-Length: %d' % n, '--max-time', '5',
                          '--data-binary', '0123456789')
        ok('length %d for a body of 10 bytes: no answer of PHP' % n, c in (0, 400) and not b, (c, e, b))

    # 30 requests on one connection at once.
    a = []
    for i in range(30):
        a += ['-o', '/tmp/c3.%d' % i, php + '?do=big&n=%d' % (i * 40000)]
    p = subprocess.run(['tools/c3', '--parallel', '--parallel-max', '30', *a], capture_output=True)
    ok('30 answers in parallel', p.returncode == 0 and all(open('/tmp/c3.%d' % i, 'rb').read() == big(i * 40000) for i in range(30)),
       p.returncode)

    # One transfer ends early, so curl resets its stream; the other uses the same connection.
    a = []
    for i in range(6):
        a += ['-sk', '--http3-only', '-o', '/dev/null', '--max-filesize', '100000', php + '?do=big&n=20000000', '--next']
    a += ['-sk', '--http3-only', '-o', '/tmp/c3.s', '-w', '%{num_connects}', php + '?do=slow']
    p = subprocess.run(['tools/c3', '--parallel', *a], capture_output=True)
    ok('6 streams are reset, the 7th is not', open('/tmp/c3.s').read().endswith('part 4\n') and p.stdout == b'0', (p.returncode, p.stdout))

    # The client goes away in the middle: it closes the connection or is killed.  The
    # server learns of the second only by the idle timeout, and PHP waits so long.
    for i in range(20):
        what = [[php + '?do=big&n=30000000', '--limit-rate', '1M'], [php + '?do=slow'],
                [php + '?do=hash', '-X', 'POST', '--data-binary', '@run/%s/share/10485760' % s.name, '--limit-rate', '1M'],
                [u + '/10485760', '--limit-rate', '1M'], [u + '/proxy/a?do=slow']][i % 5]
        p = subprocess.Popen(['tools/c3', '-o', '/dev/null', *what], stderr=subprocess.DEVNULL)
        time.sleep(0.03 + 0.01 * i)
        p.send_signal(signal.SIGINT)
        p.wait()
    t = time.monotonic()
    c, h, b, e = curl(php)
    ok('works after 20 aborts', b == b'hello\n' and time.monotonic() - t < 3, (c, e, b, time.monotonic() - t))
    ps = [subprocess.Popen(['bin/curl3', '-sko', '/dev/null', '--http3-only', '--limit-rate', '1M', php + '?do=big&n=30000000'],
                           env=dict(os.environ, LD_LIBRARY_PATH='inst/ossl35/lib')) for _ in range(4)]
    time.sleep(0.5)
    for p in ps:
        p.kill()
        p.wait()
    t = time.monotonic()
    c, h, b, e = curl(php)
    ok('works after 4 killed clients', b == b'hello\n', (c, e, b))
    print('      first answer after %.1f s' % (time.monotonic() - t))

    # listen_threads 2 to 1 while PHP answers.
    ps = [subprocess.Popen(['tools/c3', php + '?do=slow'], stdout=subprocess.PIPE) for _ in range(12)]
    time.sleep(0.3)
    subprocess.run(['./run-unit.sh', 'reconf', s.name, '1'], env=s.env)
    out = [p.communicate()[0] for p in ps]
    ok('a thread leaves while PHP answers', all(x.endswith(b'part 4\n') for x in out), out)
    time.sleep(0.5)
    log = open('run/%s/unit.log' % s.name).read()
    ok('the thread is gone', 'worker 1 is gone' in log, log[-600:])

    s.stop()
    logs = log + ''.join(open('run/%s/%s' % (s.name, f)).read() for f in ('unit.log', 'stdout'))
    # An application process also logs the broken pipe at the stop without HTTP/3.
    # PHP itself leaves memory at its exit; a leak in the router fails the test.
    php_pids = '|'.join(re.findall(r'(\d+)#\d+ "php" (?:prototype|application started)', logs)) or 'none'
    known = re.compile(r'Broken pipe|==(%s)==ERROR: LeakSanitizer|SUMMARY: .* leaked in' % php_pids)
    bad = [x for x in logs.splitlines() if re.search(r'Sanitizer|\[(alert|emerg|crit)\]', x) and not known.search(x)]
    ok('no alerts and reports', not bad, bad[:3])
    print('%d failed' % len(fails), fails)


def load(reps):
    """Each protocol in turn, on the same unitd; the router on CPU 0, PHP on CPU 1."""
    protos = (('h3', '--h3', 2), ('h2', '--alpn-list=h2', 1), ('h1', '--h1', 1))
    urls = (('PHP, hello', 'index.php', 6, ['-c', '16', '-m', '4']),
            ('PHP, 100 KB', 'index.php?do=big&n=102400', 102400, ['-c', '16', '-m', '4']),
            ('PHP, body 100 KB', 'index.php?do=hash', 40, ['-c', '16', '-m', '4', '-d', '/tmp/body100k']),
            ('file 100 B', '100', 100, ['-c', '16', '-m', '4']),
            ('file 1 MB', '1000000', 1000000, ['-c', '16', '-m', '4']))
    open('/tmp/body100k', 'wb').write(big(102400))
    for rep in range(reps):
        s = Unit('ngtcp2-ossl35', 'engine', ['NXT_H3LAB_CPU=0'])
        for p in subprocess.run(['pgrep', '-f', '^unit: "php"'], capture_output=True, text=True).stdout.split():
            subprocess.run(['taskset', '-acp', '1', p], capture_output=True)
        subprocess.run(['taskset', '-acp', '0', str(s.pid)], capture_output=True)
        for name, url, size, args in urls:
            for i in range(3):
                proto, opt, port = protos[(i + rep) % 3]
                a = args if proto != 'h1' else [x if y != '-m' else '1' for x, y in zip(args, [''] + args)]
                if proto == 'h1':           # one request at a time on a connection
                    a[a.index('-c') + 1] = '64'
                r = bench(s, url, a, port=s.base + port, proto=opt, expect=size)
                rec('app', v=proto, size=name, rep=rep, r=r)
        s.stop()


if __name__ == '__main__':
    if sys.argv[1] == 'check':
        check()
    elif sys.argv[1] == 'asan':
        check('ngtcp2-ossl35-asan')
    else:
        load(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
