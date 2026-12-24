#!/usr/bin/env python3
"""load.py PORT [SECONDS] [EXT]: eight clients (anonymous, admin, alice, bob) at
once against several processes.  Each answer must belong to the client that
asked: the account page shows the own name, a node its own title.  With EXT, the
path of ext.php, another process rebuilds all caches of site b meanwhile."""
import collections, http.client, re, subprocess, sys, threading, time, urllib.parse

PORT = int(sys.argv[1])
END = time.time() + float(sys.argv[2] if len(sys.argv) > 2 else 20)
EXT = sys.argv[3] if len(sys.argv) > 3 else None
UE = {'Content-Type': 'application/x-www-form-urlencoded'}


def rq(method, path, cookie='', body=None, headers={}):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=90)
    c.request(method, path, body, {'Host': '127.0.0.1', 'Cookie': cookie, **headers})
    r = c.getresponse()
    text = r.read().decode('utf8', 'replace')
    c.close()
    return r, text


def login(name):
    _, b = rq('GET', '/en/user/login')
    build = re.search(r'name="form_build_id" value="([^"]+)"', b[b.index('user-login-form'):]).group(1)
    r, _ = rq('POST', '/en/user/login', '', urllib.parse.urlencode({
        'name': name, 'pass': name + '-pass', 'form_build_id': build,
        'form_id': 'user_login_form', 'op': 'Log in'}), UE)
    return [v.split(';')[0] for k, v in r.getheaders() if k.lower() == 'set-cookie' and 'SESS' in v][-1]


def title(text):
    m = re.search(r'<title>([^<|]*)', text)
    return m.group(1).strip() if m else None


USERS = {'admin': login('admin'), 'alice': login('alice'), 'bob': login('bob'), '': ''}
TITLES = {n: title(rq('GET', f'/en/node/{n}')[1]) for n in range(1, 11)}
count, bad, pids, took = collections.Counter(), [], set(), []


def client(name, seed):
    i = seed
    while time.time() < END:
        i += 1
        n = i % 10 + 1
        path = '/en/user' if name and i % 3 == 0 else f'/en/node/{n}?x={i if i % 2 else 0}'
        t = time.perf_counter()
        r, b = rq('GET', path, USERS[name])
        if r.status == 302:
            r, b = rq('GET', urllib.parse.urlsplit(r.getheader('Location')).path, USERS[name])
        took.append(time.perf_counter() - t)
        count[r.status] += 1
        pids.add((r.getheader('X-Drupal-Worker') or '-').split(':')[0])
        want = name if path == '/en/user' else TITLES[n]
        if r.status != 200 or title(b) != want:
            bad.append((name, path, r.status, title(b), want))


threads = [threading.Thread(target=client, args=(u, 100 * k + j)) for j, u in enumerate(USERS) for k in range(2)]
[t.start() for t in threads]
while EXT and time.time() < END - 4:
    time.sleep(3)
    subprocess.run(['su', '-s', '/bin/sh', 'nobody', '-c', f'cd /srv/b/web && php {EXT} cr'], capture_output=True)
[t.join() for t in threads]
took.sort()
print('port', PORT, dict(count), 'processes', len(pids), 'median ms %.1f p99 %.1f' % (took[len(took) // 2] * 1e3, took[int(len(took) * .99)] * 1e3))
print('wrong answers:', len(bad), bad[:5])
sys.exit(bool(bad))
