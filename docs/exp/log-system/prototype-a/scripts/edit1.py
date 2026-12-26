import re,sys
def rd(p): return open(p).read()
def wr(p,s): open(p,'w').write(s)
def sub(p, pairs):
    s=rd(p)
    for a,b in pairs:
        assert s.count(a)==1,(p,s.count(a),a)
        s=s.replace(a,b)
    wr(p,s)

# --- writer fixes
sub('src/nxt_access_log_writer.c', [
("static nxt_uint_t nxt_access_log_left(nxt_router_access_log_t *log);\n",
 "static nxt_uint_t nxt_access_log_left(nxt_router_access_log_t *log);\nstatic nxt_bool_t nxt_access_log_is_empty(nxt_router_access_log_t *log);\n"),
("""    nxt_msec_t               deadline;
    nxt_bool_t               stop, pending;
    struct pollfd            pfd;
    nxt_access_log_result_t  ret, result;
    nxt_access_log_ring_t    *ring;
    nxt_access_log_thread_t  *t;
    nxt_router_access_log_t  *log, *next, **prev;
""","""    nxt_msec_t               deadline;
    nxt_bool_t               stop, pending;
    struct pollfd            pfd;
    nxt_access_log_result_t  ret, result;
    nxt_access_log_thread_t  *t;
    nxt_router_access_log_t  *log, *next, *prev;
"""),
("""            if (log->closing != 0
                && (ret <= NXT_ACCESS_LOG_WRITTEN
                    || (nxt_msec_int_t) (log->closing - nxt_access_log_msec())
                       <= 0))
            {
                /* No engine has this log: its last reference is gone. */

                prev = (nxt_router_access_log_t **) &t->logs;

                while (*prev != log) {
                    prev = &(*prev)->next;
                }

                *prev = log->next;

            } else {
""","""            /* No engine has a closing log: its last reference is gone. */

            if (log->closing != 0
                && (nxt_access_log_is_empty(log)
                    || (nxt_msec_int_t) (log->closing - nxt_access_log_msec())
                       <= 0))
            {
                prev = nxt_access_log_first(&t->logs);

                if (prev == log) {
                    nxt_atomic_store_release(&t->logs,
                                             (nxt_atomic_uint_t) log->next);

                } else {
                    while (prev->next != log) {
                        prev = prev->next;
                    }

                    prev->next = log->next;
                }

            } else {
"""),
("""        if (stop) {
            if (deadline == 0) {
                deadline = nxt_access_log_msec() + NXT_ACCESS_LOG_STOP;
            }

            if (result == NXT_ACCESS_LOG_EMPTY
                || (nxt_msec_int_t) (deadline - nxt_access_log_msec()) <= 0)
            {
""","""        if (stop) {

            if (deadline == 0) {
                /*
                 * One more pass writes the records of all requests that were
                 * complete before the stop.  Not "until the rings are empty":
                 * other engines still work.
                 */
                deadline = nxt_access_log_msec() + NXT_ACCESS_LOG_STOP;
                t->signaled = 0;
                nxt_thread_mutex_unlock(&t->mutex);
                continue;
            }

            if (result <= NXT_ACCESS_LOG_WRITTEN
                || (nxt_msec_int_t) (deadline - nxt_access_log_msec()) <= 0)
            {
"""),
("""            for (log = nxt_access_log_first(&t->logs);
                 log != NULL && !pending;
                 log = log->next)
            {
                ring = nxt_access_log_first(&log->rings);

                for ( /* void */ ; ring != NULL; ring = ring->next) {
                    if (nxt_atomic_load(&ring->tail)
                        != nxt_atomic_load(&ring->head))
                    {
                        pending = 1;
                        break;
                    }
                }
            }
""","""            for (log = nxt_access_log_first(&t->logs);
                 log != NULL && !pending;
                 log = log->next)
            {
                pending = !nxt_access_log_is_empty(log);
            }
"""),
("            if (!t->signaled && !stop) {\n","            if (!t->signaled) {\n"),
("""                end = nxt_memrchr(start, '\\n', limit);

                if (end == NULL) {
                    end = memchr(start + limit, '\\n', size - limit);
                }

                size = (end != NULL) ? (size_t) (end + 1 - start) : size;
""","""                end = start + limit;

                while (end != start && end[-1] != '\\n') {
                    end--;
                }

                if (end == start) {
                    end = memchr(start + limit, '\\n', size - limit);
                    end = (end != NULL) ? end + 1 : start + size;
                }

                size = end - start;
"""),
("""    if (nxt_atomic_cmp_set(&ring->waiters, 1, 0)) {
        nxt_event_engine_post""","""    if (nxt_atomic_cmp_set(&ring->waiters, 1, 0)) {
        ring->work.next = NULL;
        nxt_event_engine_post"""),
("""/* The records in memory, a slow count for the end of a log. */
""","""static nxt_bool_t
nxt_access_log_is_empty(nxt_router_access_log_t *log)
{
    nxt_access_log_ring_t  *ring;

    ring = nxt_access_log_first(&log->rings);

    for ( /* void */ ; ring != NULL; ring = ring->next) {
        if (nxt_atomic_load_acquire(&ring->tail)
            != nxt_atomic_load(&ring->head))
        {
            return 0;
        }
    }

    return 1;
}


/* The records in memory, a slow count for the end of a log. */
"""),
("""    if (!log->writer) {
        log->writer = 1;
""","""    if (!log->writer) {
        log->writer = 1;
        log->pipe = (fstat(log->fd, &st) == 0 && S_ISFIFO(st.st_mode));
"""),
("""    nxt_event_engine_t       *engine;
    nxt_access_log_ring_t    *ring;
    nxt_access_log_thread_t  *t;

    engine = task""","""    struct stat              st;
    nxt_event_engine_t       *engine;
    nxt_access_log_ring_t    *ring;
    nxt_access_log_thread_t  *t;

    engine = task"""),
("    ring->log = log;\n    nxt_queue_init(&ring->waiting);\n",
 "    ring->log = log;\n    nxt_queue_init(&ring->waiting);\n\n    ring->work.handler = nxt_router_access_log_resume;\n    ring->work.obj = ring;\n"),
])
s=rd('src/nxt_access_log_writer.c')
s=s.replace("        if (ring->engine == NULL) {\n            ring->engine = engine;\n            goto done;","        if (ring->engine == NULL) {\n            ring->engine = engine;\n            ring->work.task = &engine->task;\n            goto done;")
s=s.replace("    ring->work.handler = nxt_router_access_log_resume;\n","    ring->work.handler = nxt_router_access_log_resume;\n    ring->work.task = &engine->task;\n")
wr('src/nxt_access_log_writer.c',s)

# --- headers
sub('src/nxt_event_engine.h',[("    nxt_queue_t                joints;\n    nxt_queue_t                listen_connections;","    /* The buffer of the access log used last, and the ID of the log. */\n    nxt_access_log_ring_t      *access_log_ring;\n    uint64_t                   access_log_id;\n\n    nxt_queue_t                joints;\n    nxt_queue_t                listen_connections;")])
sub('src/nxt_main.h',[("typedef struct nxt_event_engine_s    nxt_event_engine_t;","typedef struct nxt_event_engine_s    nxt_event_engine_t;\ntypedef struct nxt_access_log_ring_s  nxt_access_log_ring_t;")])
sub('src/nxt_router.h',[
("typedef struct nxt_router_access_log_format_s  nxt_router_access_log_format_t;","typedef struct nxt_access_log_plan_s          nxt_router_access_log_format_t;"),
("    /* The link in the router's live logs and the count; under its lock. */\n    nxt_queue_link_t       link;\n    uint32_t               count;\n",
"""    /* The link in the router's live logs and the count; under its lock. */
    nxt_queue_link_t       link;
    uint32_t               count;

    /*
     * Buffered writing, see nxt_access_log_writer.c.  "buffer" is the size of
     * the ring of each engine; with 0 a request writes its record itself,
     * under the mutex above.  "id" is never used again, an address can be.
     */
    uint64_t               id;
    size_t                 buffer;
    uint8_t                wait;    /* 1 bit; a full ring: wait, not drop */
    uint8_t                writer;  /* 1 bit; the writer thread has it */
    nxt_atomic_t           rings;
    nxt_atomic_t           new_fd;
    nxt_msec_t             closing;
    nxt_router_access_log_t  *next;

    /* Only the writer thread uses these. */
    uint8_t                pipe;    /* 1 bit */
    nxt_msec_t             warned;
    nxt_access_log_ring_t  *partial;
"""),
("    nxt_router_t *router, nxt_str_t *path);\n","    nxt_router_t *router, nxt_str_t *path, size_t buffer, nxt_bool_t wait);\n"),
("    nxt_thread_spinlock_t *lock, nxt_router_access_log_t *access_log);\n/* Not static so","    nxt_thread_spinlock_t *lock, nxt_router_access_log_t *access_log);\nvoid nxt_router_access_log_count_lost(nxt_router_access_log_t *access_log);\nvoid nxt_router_access_log_destroy(nxt_router_access_log_t *access_log);\nvoid nxt_router_access_log_resume(nxt_task_t *task, void *obj, void *data);\n/* Not static so"),
])
s=rd('src/nxt_access_log.h')
s=s.replace("void nxt_access_log_engine_exit","nxt_msec_t nxt_access_log_msec(void);\n\nvoid nxt_access_log_engine_exit"); wr('src/nxt_access_log.h',s)

# --- variables
sub('src/nxt_var.c',[("nxt_str_t *\nnxt_var_get(nxt_task_t *task,","""/*
 * For a caller that compiles a template itself, as the access log does.  The
 * array of references can move while the configuration is read, so the caller
 * keeps the handler and the index, not the pointer.
 */

nxt_var_ref_t *
nxt_var_ref(nxt_tstr_state_t *state, nxt_str_t *name)
{
    return nxt_var_ref_get(state, name, NULL);
}


nxt_str_t *
nxt_var_ref_value(nxt_task_t *task, nxt_tstr_state_t *state,
    nxt_var_cache_t *cache, uint32_t index, void *ctx)
{
    nxt_var_ref_t  *ref;

    ref = state->var_refs->elts;

    return nxt_var_cache_value(task, state, cache, &ref[index], ctx);
}


nxt_str_t *
nxt_var_get(nxt_task_t *task,""")])
sub('src/nxt_var.h',[("nxt_int_t nxt_http_unknown_var_ref(","nxt_var_ref_t *nxt_var_ref(nxt_tstr_state_t *state, nxt_str_t *name);\nnxt_str_t *nxt_var_ref_value(nxt_task_t *task, nxt_tstr_state_t *state,\n    nxt_var_cache_t *cache, uint32_t index, void *ctx);\n\nnxt_int_t nxt_http_unknown_var_ref(")])
sub('src/nxt_http_variables.c',[("""{
    nxt_http_request_t  *r;

    static nxt_time_string_t  date_cache = {
        (nxt_atomic_uint_t) -1,
        nxt_http_log_date,
        "%02d/%s/%4d:%02d:%02d:%02d %c%02d%02d",
        nxt_length("31/Dec/1986:19:40:00 +0300"),
        NXT_THREAD_TIME_LOCAL,
        NXT_THREAD_TIME_SEC,
    };

    r = ctx;

    str->length = date_cache.size;

    str->start = nxt_mp_nget(r->mem_pool, str->length);
    if (nxt_slow_path(str->start == NULL)) {
        return NXT_ERROR;
    }

    str->length = nxt_thread_time_string(task->thread, &date_cache, str->start)
                  - str->start;

    return NXT_OK;
}
""","""{
    nxt_http_request_t  *r;

    r = ctx;

    str->start = nxt_mp_nget(r->mem_pool, NXT_HTTP_TIME_LOCAL_LEN);
    if (nxt_slow_path(str->start == NULL)) {
        return NXT_ERROR;
    }

    str->length = nxt_http_time_local(task->thread, str->start) - str->start;

    return NXT_OK;
}


u_char *
nxt_http_time_local(nxt_thread_t *thr, u_char *p)
{
    static nxt_time_string_t  date_cache = {
        (nxt_atomic_uint_t) -1,
        nxt_http_log_date,
        "%02d/%s/%4d:%02d:%02d:%02d %c%02d%02d",
        NXT_HTTP_TIME_LOCAL_LEN,
        NXT_THREAD_TIME_LOCAL,
        NXT_THREAD_TIME_SEC,
    };

    return nxt_thread_time_string(thr, &date_cache, p);
}
""")])
sub('src/nxt_thread_time.c',[("u_char *\nnxt_thread_time_string(nxt_thread_t *thr, nxt_time_string_t *ts, u_char *buf)\n{","""/*
 * The milliseconds of the current second.  The cached real time is taken once
 * a second, and "update" is the monotonic time of the next one, so the rest
 * is a subtraction, not a system call.
 */

nxt_uint_t
nxt_thread_realtime_msec(nxt_thread_t *thr)
{
    nxt_nsec_t            rest;
    nxt_monotonic_time_t  *now;

    now = &thr->time.now;

    nxt_thread_realtime_update(thr, now);

#if (NXT_DEBUG)

    if (nxt_slow_path(thr->log->level == NXT_LOG_DEBUG || nxt_debug)) {
        return now->realtime.nsec / 1000000;
    }

#endif

    rest = now->update - now->monotonic;

    return (rest < 1000000000) ? (1000000000 - 1 - rest) / 1000000 : 0;
}


u_char *
nxt_thread_time_string(nxt_thread_t *thr, nxt_time_string_t *ts, u_char *buf)
{""")])
s=rd('src/nxt_thread_time.h')
m=re.search(r'NXT_EXPORT nxt_realtime_t \*nxt_thread_realtime\(nxt_thread_t \*thr\);\n',s); assert m
s=s[:m.end()]+"nxt_uint_t nxt_thread_realtime_msec(nxt_thread_t *thr);\n"+s[m.end():]; wr('src/nxt_thread_time.h',s)

# --- http: per route
sub('src/nxt_http.h',[
("    uint8_t                         set_headers_encoding;    /* 1 bit */\n","    uint8_t                         set_headers_encoding;    /* 1 bit */\n\n    /* \"access_log\" of the action; not set, the choice before it stays. */\n    nxt_http_action_log_t           access_log:8;            /* 2 bits */\n"),
("struct nxt_http_action_s {\n","typedef enum {\n    NXT_HTTP_ACTION_LOG_UNSET = 0,\n    NXT_HTTP_ACTION_LOG_OFF,\n    NXT_HTTP_ACTION_LOG_ON,\n} nxt_http_action_log_t;\n\n\nstruct nxt_http_action_s {\n"),
("    uint8_t                         logged;       /* 1 bit  */\n","    uint8_t                         logged;       /* 1 bit  */\n    /* A route action has switched the access log off. */\n    uint8_t                         log_off;      /* 1 bit  */\n    /* The record waits for space in the log buffer; the log has r. */\n    uint8_t                         log_waits;    /* 1 bit  */\n"),
])
s=rd('src/nxt_http.h')
m=re.search(r'nxt_int_t nxt_http_register_variables\(void\);\n',s); assert m
s=s[:m.end()]+"\n#define NXT_HTTP_TIME_LOCAL_LEN  nxt_length(\"31/Dec/1986:19:40:00 +0300\")\n\nu_char *nxt_http_time_local(nxt_thread_t *thr, u_char *p);\n"+s[m.end():]
i=s.index("nxt_int_t nxt_http_action_init(")
s=s[:i]+s[i:]
j=s.rindex("#endif")
s=s[:j]+"""nxt_inline void
nxt_http_action_access_log(nxt_http_request_t *r, nxt_http_action_t *action)
{
    if (action->access_log != NXT_HTTP_ACTION_LOG_UNSET) {
        r->log_off = (action->access_log == NXT_HTTP_ACTION_LOG_OFF);
    }
}


"""+s[j:]
wr('src/nxt_http.h',s)
