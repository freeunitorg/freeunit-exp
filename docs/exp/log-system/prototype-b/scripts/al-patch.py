#!/usr/bin/env python3
"""al-patch.py <tree>: count the memory pool allocations of one access log record.

Adds a counter to nxt_mp_alloc(), nxt_mp_align(), nxt_mp_get() and nxt_mp_nget() (the others call these) that is
active from the call of the access log handler to the return into nxt_http_request_close_handler().
At exit the router writes /tmp/ststats/al-<pid>: records allocations bytes.
Works on master, on PR 196 and on the prototype.
"""
import sys, re
t = sys.argv[1]
def sub(path, old, new, count=1):
    s = open(path).read()
    assert s.count(old) == count, (path, old[:60], s.count(old))
    open(path, 'w').write(s.replace(old, new))

p = t + '/src/nxt_mp.c'
s = open(p).read()
inc = '''
#pragma GCC diagnostic ignored "-Wmissing-prototypes"
__thread int       nxt_al_on;
unsigned long      nxt_al_recs, nxt_al_n, nxt_al_bytes;
#define nxt_al_count(size)                                                    \\
    do {                                                                      \\
        if (nxt_al_on) {                                                      \\
            __sync_fetch_and_add(&nxt_al_n, 1);                               \\
            __sync_fetch_and_add(&nxt_al_bytes, size);                        \\
        }                                                                     \\
    } while (0)

__attribute__((destructor)) static void
nxt_al_dump(void)
{
    char  name[64];
    FILE  *f;

    if (nxt_al_recs == 0) { return; }
    snprintf(name, sizeof(name), "/tmp/ststats/al-%d", (int) getpid());
    f = fopen(name, "w");
    if (f == NULL) { return; }
    fprintf(f, "%lu %lu %lu\\n", nxt_al_recs, nxt_al_n, nxt_al_bytes);
    fclose(f);
}
'''
i = s.index('#include <nxt_main.h>') + len('#include <nxt_main.h>')
s = s[:i] + inc + s[i:]
for fn, args in (('nxt_mp_alloc', 'nxt_mp_t *mp, size_t size'), ('nxt_mp_align', 'nxt_mp_t *mp, size_t alignment, size_t size'),
                 ('nxt_mp_get', 'nxt_mp_t *mp, size_t size'), ('nxt_mp_nget', 'nxt_mp_t *mp, size_t size')):
    m = re.search(r'\n%s\(%s\)\n\{\n' % (fn, re.escape(args)), s)
    assert m, fn
    # after the declarations: the first blank line of the body
    j = s.index('\n\n', m.end())
    s = s[:j] + '\n\n    nxt_al_count(size);' + s[j:]
open(p, 'w').write(s)

p = t + '/src/nxt_http_request.c'
s = open(p).read()
old = '''                access_log->handler(task, r, access_log, rtcf->log_format);
                return;'''
assert s.count(old) == 1
s = s.replace(old, '''                { extern __thread int nxt_al_on; extern unsigned long nxt_al_recs;
                  nxt_al_on = 1; __sync_fetch_and_add(&nxt_al_recs, 1); }
                access_log->handler(task, r, access_log, rtcf->log_format);
                return;''')
old = '''    nxt_debug(task, "http request close handler");
'''
assert s.count(old) == 1
s = s.replace(old, '''    { extern __thread int nxt_al_on; nxt_al_on = 0; }

    nxt_debug(task, "http request close handler");
''')
open(p, 'w').write(s)
print('patched', t)
