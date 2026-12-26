#!/usr/bin/env python3
"""alloccount.py TREE : count pool allocations inside nxt_router_access_log_writer(); each record adds a line to /tmp/alloc.txt."""
import re, sys
T = sys.argv[1]; p = T + '/src/nxt_mp.c'; s = open(p).read()
s = s.replace('#include <nxt_main.h>\n', '#include <nxt_main.h>\n__thread int alog_in; __thread unsigned long alog_calls, alog_size;\n#define ALOG_C(n) do { if (alog_in) { alog_calls++; alog_size += (n); } } while (0)\n', 1)
for f in ('nxt_mp_get', 'nxt_mp_nget', 'nxt_mp_alloc', 'nxt_mp_align'):
    m = re.search(r'\n' + f + r'\((.*?)\)\n\{\n', s, re.S); assert m, f
    b = s.index('\n\n', m.end())  # after the declarations
    s = s[:b] + '\n    ALOG_C(size);' + s[b:]
open(p, 'w').write(s)
p = T + '/src/nxt_router_access_log.c'; s = open(p).read()
s = s.replace('#include <nxt_checked.h>\n', '#include <nxt_checked.h>\nextern __thread int alog_in; extern __thread unsigned long alog_calls, alog_size;\n', 1)
if 'nxt_access_log_collect(task, r, format, &values)' in s:
    s = s.replace('    ret = nxt_access_log_collect(task, r, format, &values);\n', '    alog_in = 1; alog_calls = alog_size = 0;\n    ret = nxt_access_log_collect(task, r, format, &values);\n', 1)
else:
    s = s.replace('    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));', '    alog_in = 1; alog_calls = alog_size = 0;\n    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));', 1)
i = s.index('close:\n'); s = s[:i] + 'close:\n    alog_in = 0; { FILE *f = fopen("/tmp/alloc.txt", "a"); if (f) { fprintf(f, "%lu %lu\\n", alog_calls, alog_size); fclose(f); } }\n' + s[i + 7:]
open(p, 'w').write(s)
