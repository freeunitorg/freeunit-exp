#!/usr/bin/env python3
"""st-patch.py <tree>: add stage timers (rdtsc) to the access log path of a tree copy.
Works on master 6c39190c and on PR 196 (dd880a10).  The patched tree is for measurement only.

Stages (dumped to /tmp/ststats/<pid> at exit as: id cycles count):
  0 total of the handler    1 ctx alloc        2 text render (nxt_tstr_query)
  3 json: member render     4 json: sanitize   5 json: object build
  6 json: length pass       7 json: alloc      8 json: print pass (with escaping)
  9 mutex lock             10 repair + marker 11 write()      12 unlock
 13 var: value lookup + handler (mask)   14 var: escape length scan (mask)   15 var: alloc + copy pass (mask)
 18 semconv: 2 variables   19 semconv: timestamp   20 semconv: attributes   21 semconv: object build
 22 json total (obj or semconv)
Stages 13-15 are timed only when their bit is set in NXT_ST_MASK (decimal), because 7 variables
times 3 pairs of rdtsc would add more time than they measure.
"""
import sys, re
t = sys.argv[1]

def sub(path, old, new, count=1):
    s = open(path).read()
    assert s.count(old) >= 1, (path, old[:60])
    assert count == 0 or s.count(old) == count, (path, old[:60], s.count(old))
    s = s.replace(old, new)
    open(path, 'w').write(s)

open(t + '/src/nxt_st.h', 'w').write(r'''
#ifndef _NXT_ST_H_INCLUDED_
#define _NXT_ST_H_INCLUDED_
#include <x86intrin.h>
#define NXT_ST_N  32
typedef struct { uint64_t tsc[NXT_ST_N]; uint64_t n[NXT_ST_N]; } nxt_st_t;
extern __thread nxt_st_t  *nxt_st_tls;
extern uint32_t  nxt_st_mask;
nxt_st_t *nxt_st_get(void);
#define nxt_st_now()  __rdtsc()
#define nxt_st_add(id, t0)                                                    \
    do {                                                                      \
        uint64_t  t1_ = __rdtsc();                                            \
        nxt_st_t  *s_ = nxt_st_tls;                                           \
        if (s_ == NULL) { s_ = nxt_st_get(); }                                \
        s_->tsc[id] += t1_ - (t0); s_->n[id]++; (t0) = t1_;                   \
    } while (0)
#define nxt_st_begin(id)  ((nxt_st_mask & (1u << (id))) ? __rdtsc() : 0)
#define nxt_st_end(id, t0)                                                    \
    do {                                                                      \
        if (nxt_st_mask & (1u << (id))) {                                     \
            uint64_t  t1_ = __rdtsc();                                        \
            nxt_st_t  *s_ = nxt_st_tls;                                       \
            if (s_ == NULL) { s_ = nxt_st_get(); }                            \
            s_->tsc[id] += t1_ - (t0); s_->n[id]++;                           \
        }                                                                     \
    } while (0)
#endif
''')

# --- the store, in libnxt
p = t + '/src/nxt_var.c'
sub(p, '#include <nxt_checked.h>\n', r'''#include <nxt_checked.h>
#include <nxt_st.h>

#pragma GCC diagnostic ignored "-Wmissing-prototypes"
static nxt_st_t  nxt_st_slots[64] __attribute__((aligned(64)));
static unsigned  nxt_st_used;
__thread nxt_st_t  *nxt_st_tls;
uint32_t  nxt_st_mask;

nxt_st_t *
nxt_st_get(void)
{
    unsigned  i = __sync_fetch_and_add(&nxt_st_used, 1);
    nxt_st_tls = &nxt_st_slots[i % 64];
    return nxt_st_tls;
}

__attribute__((constructor)) static void
nxt_st_init(void)
{
    char  *e = getenv("NXT_ST_MASK");
    nxt_st_mask = (e != NULL) ? (uint32_t) atoi(e) : 0;
}

__attribute__((destructor)) static void
nxt_st_dump(void)
{
    int       i, k;
    char      name[64];
    FILE      *f;
    uint64_t  c, n;

    if (nxt_st_used == 0) { return; }
    snprintf(name, sizeof(name), "/tmp/ststats/%d", (int) getpid());
    f = fopen(name, "w");
    if (f == NULL) { return; }
    for (i = 0; i < NXT_ST_N; i++) {
        c = 0; n = 0;
        for (k = 0; k < 64; k++) { c += nxt_st_slots[k].tsc[i]; n += nxt_st_slots[k].n[i]; }
        if (n != 0) { fprintf(f, "%d %lu %lu\n", i, (unsigned long) c, (unsigned long) n); }
    }
    fclose(f);
}
''')
sub(p, '''        value = nxt_var_cache_value(task, state, cache, &ref[index], ctx);
        if (nxt_slow_path(value == NULL)) {
            return NXT_ERROR;
        }

        part = nxt_array_add(&parts);''', '''        st13 = nxt_st_begin(13);
        value = nxt_var_cache_value(task, state, cache, &ref[index], ctx);
        nxt_st_end(13, st13);
        if (nxt_slow_path(value == NULL)) {
            return NXT_ERROR;
        }

        part = nxt_array_add(&parts);''')
sub(p, '''        if (flags & NXT_VAR_ESCAPE) {
            size = nxt_var_escape_length(value->start, value->length);
            escaped += size - value->length;''', '''        if (flags & NXT_VAR_ESCAPE) {
            st13 = nxt_st_begin(14);
            size = nxt_var_escape_length(value->start, value->length);
            nxt_st_end(14, st13);
            escaped += size - value->length;''')
sub(p, '''    p = nxt_mp_nget(cache->pool, length);
    if (nxt_slow_path(p == NULL)) {
        return NXT_ERROR;
    }

    str->length = length;
    str->start = p;

    part = parts.elts;''', '''    st13 = nxt_st_begin(15);
    p = nxt_mp_nget(cache->pool, length);
    if (nxt_slow_path(p == NULL)) {
        return NXT_ERROR;
    }

    str->length = length;
    str->start = p;

    part = parts.elts;''')
sub(p, '''    nxt_assert(p == str->start + str->length);

    return NXT_OK;
}


nxt_str_t *
nxt_var_get(''', '''    nxt_assert(p == str->start + str->length);
    nxt_st_end(15, st13);

    return NXT_OK;
}


nxt_str_t *
nxt_var_get(''')
sub(p, '''    nxt_var_sub_t  *subs;

    nxt_memzero(&parts, sizeof(nxt_array_t));''', '''    nxt_var_sub_t  *subs;
    uint64_t       st13;

    nxt_memzero(&parts, sizeof(nxt_array_t));''')

# --- the access log
p = t + '/src/nxt_router_access_log.c'
sub(p, '#include <nxt_checked.h>\n', '#include <nxt_checked.h>\n#include <nxt_st.h>\n')
sub(p, '''    nxt_int_t                    ret;
    nxt_router_access_log_ctx_t  *ctx;

    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));''', '''    nxt_int_t                    ret;
    nxt_router_access_log_ctx_t  *ctx;
    uint64_t                     st0, st;

    st0 = st = nxt_st_now();

    ctx = nxt_mp_get(r->mem_pool, sizeof(nxt_router_access_log_ctx_t));''')
s = open(p).read()
if 'format->semconv' in s:
    sub(p, '''    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);

    } else if (format->semconv) {
        ret = nxt_router_access_log_semconv(task, r, ctx, format);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
    }
''', '''    nxt_st_add(1, st);

    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);
        nxt_st_add(2, st);

    } else if (format->semconv) {
        ret = nxt_router_access_log_semconv(task, r, ctx, format);
        nxt_st_add(22, st);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
        nxt_st_add(22, st);
    }
''')
else:
    sub(p, '''    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
    }
''', '''    nxt_st_add(1, st);

    if (format->tstr != NULL) {
        ret = nxt_router_access_log_text(task, r, ctx, format->tstr);
        nxt_st_add(2, st);

    } else {
        ret = nxt_router_access_log_json(task, r, ctx, format);
        nxt_st_add(22, st);
    }
''')
sub(p, '''    nxt_router_access_log_record(task, access_log, ctx->text.start,
                                 ctx->text.length);

close:
''', '''    nxt_router_access_log_record(task, access_log, ctx->text.start,
                                 ctx->text.length);
    nxt_st_add(0, st0);

close:
''')
sub(p, '''    const char  *reason;

    nxt_thread_mutex_lock(&access_log->mutex);

    if (nxt_router_access_log_repair(access_log) != NXT_OK) {
        reason = "the previous record is still torn";

    } else if (nxt_router_access_log_mark_lost(access_log) != NXT_OK) {
        reason = "the loss marker could not be written";

    } else if (nxt_router_access_log_write(access_log, start, length)
               != NXT_OK)
    {
        reason = "the write did not complete";

    } else {
        reason = NULL;
    }

    if (reason != NULL) {
        nxt_router_access_log_count_lost(access_log);
    }

    nxt_thread_mutex_unlock(&access_log->mutex);
''', '''    const char  *reason;
    uint64_t    st;

    st = nxt_st_now();

    nxt_thread_mutex_lock(&access_log->mutex);

    nxt_st_add(9, st);

    reason = NULL;

    if (nxt_router_access_log_repair(access_log) != NXT_OK) {
        reason = "the previous record is still torn";

    } else if (nxt_router_access_log_mark_lost(access_log) != NXT_OK) {
        reason = "the loss marker could not be written";
    }

    nxt_st_add(10, st);

    if (reason == NULL
        && nxt_router_access_log_write(access_log, start, length) != NXT_OK)
    {
        reason = "the write did not complete";
    }

    nxt_st_add(11, st);

    if (reason != NULL) {
        nxt_router_access_log_count_lost(access_log);
    }

    nxt_thread_mutex_unlock(&access_log->mutex);

    nxt_st_add(12, st);
''')
# json object path
sub(p, '''    rtcf = r->conf->socket_conf->router_conf;

    value = nxt_conf_create_object(r->mem_pool, format->nmembers);
    if (nxt_slow_path(value == NULL)) {
        return NXT_ERROR;
    }

    for (i = 0; i < format->nmembers; i++) {
        member = &format->member[i];
''', '''    rtcf = r->conf->socket_conf->router_conf;

    st = nxt_st_now();

    value = nxt_conf_create_object(r->mem_pool, format->nmembers);
    if (nxt_slow_path(value == NULL)) {
        return NXT_ERROR;
    }

    nxt_st_add(5, st);

    for (i = 0; i < format->nmembers; i++) {
        member = &format->member[i];
''')
sub(p, '''         * router at a different file after a restart.
         */

        ret = nxt_utf8_sanitize(r->mem_pool, &str, &str);
        if (nxt_slow_path(ret != NXT_OK)) {
            return NXT_ERROR;
        }

        nxt_conf_set_member_string(value, &member->name, &str, i);
    }
''', '''         * router at a different file after a restart.
         */

        nxt_st_add(3, st);

        ret = nxt_utf8_sanitize(r->mem_pool, &str, &str);
        if (nxt_slow_path(ret != NXT_OK)) {
            return NXT_ERROR;
        }

        nxt_st_add(4, st);

        nxt_conf_set_member_string(value, &member->name, &str, i);

        nxt_st_add(5, st);
    }
''')
sub(p, '''    nxt_conf_value_t                *value;
    nxt_router_conf_t               *rtcf;
    nxt_router_access_log_member_t  *member;

    rtcf = r->conf->socket_conf->router_conf;
''', '''    nxt_conf_value_t                *value;
    nxt_router_conf_t               *rtcf;
    nxt_router_access_log_member_t  *member;
    uint64_t                        st;

    rtcf = r->conf->socket_conf->router_conf;
''')
# the print part (in _json on master, in _print on PR 196)
sub(p, '''    if (nxt_slow_path(nxt_size_add(nxt_conf_json_length(value, NULL), 1, &size)
                      != 0))
    {
        return NXT_ERROR;
    }

    p = nxt_mp_nget(r->mem_pool, size);
    if (nxt_slow_path(p == NULL)) {
        return NXT_ERROR;
    }

    ctx->text.start = p;

    p = nxt_conf_json_print(p, value, NULL);
    *p++ = '\\n';

    ctx->text.length = p - ctx->text.start;
''', '''    st = nxt_st_now();

    if (nxt_slow_path(nxt_size_add(nxt_conf_json_length(value, NULL), 1, &size)
                      != 0))
    {
        return NXT_ERROR;
    }

    nxt_st_add(6, st);

    p = nxt_mp_nget(r->mem_pool, size);
    if (nxt_slow_path(p == NULL)) {
        return NXT_ERROR;
    }

    nxt_st_add(7, st);

    ctx->text.start = p;

    p = nxt_conf_json_print(p, value, NULL);
    *p++ = '\\n';

    ctx->text.length = p - ctx->text.start;

    nxt_st_add(8, st);
''')
s = open(p).read()
if 'format->semconv' in s:
    sub(p, '''    u_char  *p;
    size_t  size;

    /*
     * The record and "\\n".''', '''    u_char    *p;
    size_t    size;
    uint64_t  st;

    /*
     * The record and "\\n".''')
    sub(p, '''    nxt_realtime_t                now;
    nxt_router_access_log_attr_t  attr[NXT_ACCESS_LOG_ATTRS];

    rtcf = r->conf->socket_conf->router_conf;
''', '''    nxt_realtime_t                now;
    nxt_router_access_log_attr_t  attr[NXT_ACCESS_LOG_ATTRS];
    uint64_t                      st;

    st = nxt_st_now();

    rtcf = r->conf->socket_conf->router_conf;
''')
    sub(p, '''    n = 0;

    nxt_realtime(&now);''', '''    n = 0;

    nxt_st_add(18, st);

    nxt_realtime(&now);''')
    sub(p, '''    nxt_router_access_log_str(attr, &n, "timestamp", timestamp, p - timestamp);''',
        '''    nxt_st_add(19, st);

    nxt_router_access_log_str(attr, &n, "timestamp", timestamp, p - timestamp);''')
    sub(p, '''    attr[n - 1].type = NXT_ACCESS_LOG_NUMBER;

    value = nxt_conf_create_object(r->mem_pool, n);''', '''    attr[n - 1].type = NXT_ACCESS_LOG_NUMBER;

    nxt_st_add(20, st);

    value = nxt_conf_create_object(r->mem_pool, n);''')
    sub(p, '''        nxt_conf_set_member(value, &attr[i].name, array, i);
    }

    return nxt_router_access_log_print(r, ctx, value);''', '''        nxt_conf_set_member(value, &attr[i].name, array, i);
    }

    nxt_st_add(21, st);

    return nxt_router_access_log_print(r, ctx, value);''')
print('patched', t)
