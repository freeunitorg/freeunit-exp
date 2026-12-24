#!/usr/bin/env python3
"""reload.py [N]: edits files of the module "hotmod" on site b and measures the
time from an edit to the first answer with the new content (redirects followed).
Inside the container, after RELOAD=custom sites.sh and
  cd /srv/b/web && su -s /bin/sh nobody -c "php TEST/ext.php install hotmod"
"""
import http.client, re, statistics, sys, time

N = int(sys.argv[1]) if len(sys.argv) > 1 else 5
M = '/srv/b/web/modules/hotmod/'
HOOK = "  #[Hook('hotmod_info')]\n  public function n%d(): array { return ['N%d']; }\n}\n"


def get(path='/en/hot'):
    hops = 0
    while True:
        c = http.client.HTTPConnection('127.0.0.1', 8311, timeout=60)
        c.request('GET', path, headers={'Host': '127.0.0.1'})
        r = c.getresponse()
        body = r.read().decode()
        c.close()
        if r.status != 307:
            return r.status, body.strip(), hops
        hops += 1
        path = r.getheader('Location')
        assert hops < 5, 'redirect loop'


CASES = {
    'nothing changed': (None, None, ''),
    'class body': ('src/Controller/HotController.php', "const C = 'C%d'", 'C%d'),
    '.module hook body': ('hotmod.module', "['M%d']", 'M%d'),
    'template': ('templates/hotmod-page.html.twig', 'T%d ', 'T%d '),
    'routing.yml': ('hotmod.routing.yml', "'R%d'", 'R%d'),
    'services.yml': ('hotmod.services.yml', "'S%d'", 'S%d'),
    'new hook method': ('src/Hook/HotHooks.php', None, 'N%d'),
}

wrong = 0
print('first', get())
for name, (file, pattern, want) in CASES.items():
    times, hops = [], 0
    for i in range(N):
        get(), get()
        # Drupal's own file cache compares modification times in whole seconds.
        time.sleep(1.1 if name in ('services.yml', 'new hook method') else 0.3)
        w = ''
        if file:
            s = open(M + file).read()
            if pattern:
                rx = re.escape(pattern).replace('%d', r'(\d+)')
                k = int(re.search(rx, s).group(1)) + 1
                s = re.sub(rx, lambda m: pattern % k, s, count=1)
            else:
                k = i + 1
                s = s.rstrip()[:-1] + HOOK % (k, k)
            open(M + file, 'w').write(s)
            w = want % k
        t = time.perf_counter()
        status, body, h = get()
        times.append((time.perf_counter() - t) * 1e3)
        hops += h
        if status != 200 or w not in body:
            wrong += 1
            print('WRONG', name, status, w, body[:200])
    print(f'{name:18} median {statistics.median(times):6.1f} ms  max {max(times):6.1f}  redirects {hops}/{N}')
print('wrong answers:', wrong)
sys.exit(wrong != 0)
