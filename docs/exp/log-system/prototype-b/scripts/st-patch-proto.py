#!/usr/bin/env python3
"""st-patch-proto.py <tree>: stage timers for the prototype tree (see st-patch.py for the method).
Stages: 0 total of the handler, 2 text render, 22 JSON building (classic or compiled), 23 emit
(the sync record with its write(), or the copy into the ring)."""
import sys
t = sys.argv[1]
def sub(path, old, new, count=1):
    s = open(path).read()
    assert s.count(old) == count, (path, old[:60], s.count(old))
    open(path, 'w').write(s.replace(old, new))
src = open(__file__.replace('st-patch-proto.py', 'st-patch.py')).read()
# the header and the store are the same as in st-patch.py
h0 = src.index("open(t + '/src/nxt_st.h', 'w').write(r'''") + len("open(t + '/src/nxt_st.h', 'w').write(r'''")
open(t + '/src/nxt_st.h', 'w').write(src[h0:src.index("''')", h0)])
s0 = src.index("sub(p, '#include <nxt_checked.h>\\n', r'''") + len("sub(p, '#include <nxt_checked.h>\\n', r'''")
store = src[s0:src.index("''')", s0)]
sub(t + '/src/nxt_var.c', '#include <nxt_checked.h>\n', store)
p = t + '/src/nxt_router_access_log.c'
sub(p, '#include <nxt_checked.h>\n', '#include <nxt_checked.h>\n#include <nxt_st.h>\n')
sub(p, '''    nxt_int_t                    ret;
    nxt_router_access_log_ctx_t  *ctx;

    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));''', '''    nxt_int_t                    ret;
    nxt_router_access_log_ctx_t  *ctx;
    uint64_t                     st0, st;

    st0 = st = nxt_st_now();

    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));''')
sub(p, '''    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);

    } else if (format->semconv) {
        ret = nxt_router_access_log_semconv_fast(task, r, format, &ctx->text);

    } else if (format->compiled) {
        ret = nxt_router_access_log_fast(task, r, format, &ctx->text);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
    }
''', '''    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);
        nxt_st_add(2, st);

    } else if (format->semconv) {
        ret = nxt_router_access_log_semconv_fast(task, r, format, &ctx->text);
        nxt_st_add(22, st);

    } else if (format->compiled) {
        ret = nxt_router_access_log_fast(task, r, format, &ctx->text);
        nxt_st_add(22, st);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
        nxt_st_add(22, st);
    }
''')
sub(p, '''        nxt_router_access_log_append(task, access_log, ctx->text.start,
                                     ctx->text.length);
    }

close:
''', '''        nxt_router_access_log_append(task, access_log, ctx->text.start,
                                     ctx->text.length);
    }

    nxt_st_add(23, st);
    nxt_st_add(0, st0);

close:
''')
print('patched', t)
