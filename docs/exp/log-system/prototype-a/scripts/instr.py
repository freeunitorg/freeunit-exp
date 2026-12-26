#!/usr/bin/env python3
"""instr.py TREE : add rdtsc phase counters to the access log path of a COPY of master or PR 196.
The router prints the table at exit to /tmp/alog.prof, one line for each thread that logged."""
import sys, re
T = sys.argv[1]
PH = ['VALUE', 'ESCLEN', 'VALLOC', 'VCOPY', 'QUERY', 'SANIT', 'SETMEM', 'JLEN', 'JALLOC', 'JPRINT', 'ATTRS', 'OBJALLOC', 'LOCK', 'STATE', 'WRITE', 'UNLOCK', 'CTX', 'CALIB']
h = '#ifndef ALOG_PROF_H\n#define ALOG_PROF_H\n#include <x86intrin.h>\nenum {' + ','.join('PH_' + p for p in PH) + ''',PH_N};
typedef struct { uint64_t c[PH_N], k[PH_N], rec, bytes; } alog_prof_t;
extern alog_prof_t alog_prof[64]; extern int alog_prof_n; extern __thread alog_prof_t *alog_p; extern __thread uint64_t alog_last;
static inline void alog_start(void) { if (!alog_p) alog_p = &alog_prof[__sync_fetch_and_add(&alog_prof_n, 1)]; alog_last = __rdtsc(); }
static inline void alog_mark(int ph) { uint64_t t; if (!alog_p) alog_start(); t = __rdtsc(); alog_p->c[ph] += t - alog_last; alog_p->k[ph]++; alog_last = t; }
#endif
'''
open(T + '/src/alog_prof.h', 'w').write(h)
def sub(p, pairs):
    s = open(T + '/' + p).read()
    for a, b in pairs:
        assert s.count(a) == 1, (p, s.count(a), a)
        s = s.replace(a, b)
    open(T + '/' + p, 'w').write(s)
sub('src/nxt_var.c', [
 ('#include <nxt_checked.h>\n', '#include <nxt_checked.h>\n#include <alog_prof.h>\n'),
 ('    subs = nxt_var_subs(var);\n\n    length = var->length;', '    subs = nxt_var_subs(var);\n    alog_mark(PH_QUERY);\n\n    length = var->length;'),
 ('        *part = value;\n\n        length -= subs[i].length;\n', '        *part = value;\n        alog_mark(PH_VALUE);\n\n        length -= subs[i].length;\n'),
 ('            length += 1;\n        }\n    }\n', '            length += 1;\n        }\n        alog_mark(PH_ESCLEN);\n    }\n'),
 ('    str->length = length;\n    str->start = p;\n\n    part = parts.elts;', '    str->length = length;\n    str->start = p;\n    alog_mark(PH_VALLOC);\n\n    part = parts.elts;'),
 ('    nxt_assert(p == str->start + str->length);\n\n    return NXT_OK;', '    nxt_assert(p == str->start + str->length);\n    alog_mark(PH_VCOPY);\n\n    return NXT_OK;'),
])
P = [
 ('#include <nxt_checked.h>\n', '''#include <nxt_checked.h>
#include <alog_prof.h>
alog_prof_t alog_prof[64]; int alog_prof_n; __thread alog_prof_t *alog_p; __thread uint64_t alog_last;
__attribute__((destructor)) static void alog_dump(void) {
    int i, j; FILE *f; if (!alog_prof_n) return; f = fopen("/tmp/alog.prof", "w"); if (!f) return;
    for (i = 0; i < 1000; i++) alog_mark(PH_CALIB);
    for (i = 0; i < alog_prof_n; i++) { fprintf(f, "%lu %lu", (unsigned long) alog_prof[i].rec, (unsigned long) alog_prof[i].bytes);
        for (j = 0; j < PH_N; j++) fprintf(f, " %lu:%lu", (unsigned long) alog_prof[i].c[j], (unsigned long) alog_prof[i].k[j]); fprintf(f, "\\n"); }
    fclose(f);
}
'''),
 ('    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));', '    alog_start(); alog_p->rec++;\n    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));'),
 ('    if (format->tstr != NULL) {\n        ret = nxt_router', '    alog_mark(PH_CTX);\n    if (format->tstr != NULL) {\n        ret = nxt_router'),
 ('    const char  *reason;\n\n    nxt_thread_mutex_lock(&access_log->mutex);', '    const char  *reason;\n\n    alog_p->bytes += length;\n    alog_mark(PH_CTX);\n    nxt_thread_mutex_lock(&access_log->mutex);\n    alog_mark(PH_LOCK);'),
 ('    nxt_thread_mutex_unlock(&access_log->mutex);\n\n    if (reason != NULL) {\n        nxt_router', '    alog_mark(PH_STATE);\n    nxt_thread_mutex_unlock(&access_log->mutex);\n    alog_mark(PH_UNLOCK);\n\n    if (reason != NULL) {\n        nxt_router'),
 ('    return write(fd, start, length);', '    { ssize_t wn; alog_mark(PH_STATE); wn = write(fd, start, length); alog_mark(PH_WRITE); return wn; }'),
]
s = open(T + '/src/nxt_router_access_log.c').read()
P += [
 ('    value = nxt_conf_create_object(r->mem_pool, format->nmembers);\n', '    value = nxt_conf_create_object(r->mem_pool, format->nmembers);\n    alog_mark(PH_OBJALLOC);\n'),
 ('        ret = nxt_utf8_sanitize(r->mem_pool, &str, &str);\n', '        alog_mark(PH_QUERY);\n        ret = nxt_utf8_sanitize(r->mem_pool, &str, &str);\n        alog_mark(PH_SANIT);\n'),
 ('        nxt_conf_set_member_string(value, &member->name, &str, i);\n', '        nxt_conf_set_member_string(value, &member->name, &str, i);\n        alog_mark(PH_SETMEM);\n'),
 ('    p = nxt_mp_nget(r->mem_pool, size);\n', '    alog_mark(PH_JLEN);\n    p = nxt_mp_nget(r->mem_pool, size);\n    alog_mark(PH_JALLOC);\n'),
 ("    *p++ = '\\n';\n\n    ctx->text.length = p - ctx->text.start;", "    *p++ = '\\n';\n    alog_mark(PH_JPRINT);\n\n    ctx->text.length = p - ctx->text.start;"),
]
if 'semconv' in s:
    P += [
     ('    n = 0;\n\n    nxt_realtime(&now);', '    alog_mark(PH_QUERY);\n    n = 0;\n\n    nxt_realtime(&now);'),
     ('    value = nxt_conf_create_object(r->mem_pool, n);\n', '    alog_mark(PH_ATTRS);\n    value = nxt_conf_create_object(r->mem_pool, n);\n    alog_mark(PH_OBJALLOC);\n'),
     ('        ret = nxt_utf8_sanitize(r->mem_pool, &str, &attr[i].str);\n', '        alog_mark(PH_SETMEM);\n        ret = nxt_utf8_sanitize(r->mem_pool, &str, &attr[i].str);\n        alog_mark(PH_SANIT);\n'),
     ('        nxt_conf_set_member(value, &attr[i].name, array, i);\n    }\n', '        nxt_conf_set_member(value, &attr[i].name, array, i);\n    }\n    alog_mark(PH_SETMEM);\n'),
    ]
sub('src/nxt_router_access_log.c', P)
