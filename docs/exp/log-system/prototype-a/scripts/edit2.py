import re
def rd(p): return open(p).read()
def wr(p,s): open(p,'w').write(s)
def sub(p, pairs):
    s=rd(p)
    for a,b in pairs:
        assert s.count(a)==1,(p,s.count(a),a)
        s=s.replace(a,b)
    wr(p,s)
s=rd('src/nxt_http.h')
j=s.rindex("#endif")
s=s[:j]+"""#define NXT_HTTP_TIME_LOCAL_LEN  nxt_length("31/Dec/1986:19:40:00 +0300")

u_char *nxt_http_time_local(nxt_thread_t *thr, u_char *p);


nxt_inline void
nxt_http_action_access_log(nxt_http_request_t *r, nxt_http_action_t *action)
{
    if (action->access_log != NXT_HTTP_ACTION_LOG_UNSET) {
        r->log_off = (action->access_log == NXT_HTTP_ACTION_LOG_OFF);
    }
}


"""+s[j:]
wr('src/nxt_http.h',s)
sub('src/nxt_http.h',[("    nxt_conf_value_t                *set_headers;\n    nxt_conf_value_t                *pass;\n","    nxt_conf_value_t                *set_headers;\n    nxt_conf_value_t                *access_log;\n    nxt_conf_value_t                *pass;\n")])
sub('src/nxt_http_route.c',[
("""    {
        nxt_string("pass"),
        NXT_CONF_MAP_PTR,
        offsetof(nxt_http_action_conf_t, pass)
    },
""","""    {
        nxt_string("access_log"),
        NXT_CONF_MAP_PTR,
        offsetof(nxt_http_action_conf_t, access_log)
    },
    {
        nxt_string("pass"),
        NXT_CONF_MAP_PTR,
        offsetof(nxt_http_action_conf_t, pass)
    },
"""),
("""    if (acf.ret != NULL) {
        return nxt_http_return_init(rtcf, action, &acf);""","""    if (acf.access_log != NULL) {
        action->access_log = nxt_conf_get_boolean(acf.access_log)
                             ? NXT_HTTP_ACTION_LOG_ON
                             : NXT_HTTP_ACTION_LOG_OFF;
    }

    if (acf.ret != NULL) {
        return nxt_http_return_init(rtcf, action, &acf);"""),
("                r->action = action;\n            }\n","                r->action = action;\n                nxt_http_action_access_log(r, action);\n            }\n"),
])
sub('src/nxt_http_static.c',[("        r->action = action->fallback;\n","        r->action = action->fallback;\n        nxt_http_action_access_log(r, r->action);\n")])
sub('src/nxt_conf_validation.c',[
("""        .validator  = nxt_conf_vldt_object_iterator,
        .u.object   = nxt_conf_vldt_response_header,
    },

    NXT_CONF_VLDT_END
};


static nxt_conf_vldt_object_t  nxt_conf_vldt_pass_action_members[]""","""        .validator  = nxt_conf_vldt_object_iterator,
        .u.object   = nxt_conf_vldt_response_header,
    },
    {
        .name       = nxt_string("access_log"),
        .type       = NXT_CONF_VLDT_BOOLEAN,
    },

    NXT_CONF_VLDT_END
};


static nxt_conf_vldt_object_t  nxt_conf_vldt_pass_action_members[]"""),
])
s=rd('src/nxt_conf_validation.c')
i=s.index("static nxt_conf_vldt_object_t  nxt_conf_vldt_access_log_members[] = {"); j=s.index("    NXT_CONF_VLDT_END",i)
s=s[:j].rstrip()+"""
    {
        .name       = nxt_string("buffer"),
        .type       = NXT_CONF_VLDT_INTEGER,
        .validator  = nxt_conf_vldt_access_log_buffer,
    },
    {
        .name       = nxt_string("overflow"),
        .type       = NXT_CONF_VLDT_STRING,
        .validator  = nxt_conf_vldt_access_log_overflow,
    },

"""+s[j:]
s=s.replace("static nxt_int_t nxt_conf_vldt_access_log_format(nxt_conf_validation_t *vldt,","static nxt_int_t nxt_conf_vldt_access_log_buffer(nxt_conf_validation_t *vldt,\n    nxt_conf_value_t *value, void *data);\nstatic nxt_int_t nxt_conf_vldt_access_log_overflow(nxt_conf_validation_t *vldt,\n    nxt_conf_value_t *value, void *data);\nstatic nxt_int_t nxt_conf_vldt_access_log_format(nxt_conf_validation_t *vldt,",1)
k=s.index("static nxt_int_t\nnxt_conf_vldt_access_log_format(nxt_conf_validation_t *vldt,")
s=s[:k]+"""static nxt_int_t
nxt_conf_vldt_access_log_buffer(nxt_conf_validation_t *vldt,
    nxt_conf_value_t *value, void *data)
{
    double  size;

    size = nxt_conf_get_number(value);

    if (size != 0 && (size < 16 * 1024 || size > 64 * 1024 * 1024)) {
        return nxt_conf_vldt_error(vldt, "The \\"buffer\\" of the access log "
                                   "must be 0 or a number between 16384 and "
                                   "67108864.");
    }

    return NXT_OK;
}


static nxt_int_t
nxt_conf_vldt_access_log_overflow(nxt_conf_validation_t *vldt,
    nxt_conf_value_t *value, void *data)
{
    nxt_str_t  str;

    nxt_conf_get_string(value, &str);

    if (nxt_str_eq(&str, "drop", 4) || nxt_str_eq(&str, "wait", 4)) {
        return NXT_OK;
    }

    return nxt_conf_vldt_error(vldt, "The \\"overflow\\" of the access log must "
                               "be \\"drop\\" or \\"wait\\".");
}


"""+s[k:]
wr('src/nxt_conf_validation.c',s)
sub('src/nxt_http_request.c',[
("""    if (!r->logged) {
        r->logged = 1;

        if (rtcf->access_log != NULL) {
            access_log""","""    if (nxt_slow_path(r->log_waits)) {
        /* The log closes the request when the record has its place. */
        return;
    }

    if (!r->logged) {
        r->logged = 1;

        /* A route that is switched off costs these two tests. */

        if (rtcf->access_log != NULL && !r->log_off) {
            access_log"""),
])
sub('src/nxt_runtime.c',[("    if (rt->type == NXT_PROCESS_MAIN) {\n        if (rt->pid_file != NULL) {","    if (rt->type == NXT_PROCESS_ROUTER) {\n        nxt_access_log_writer_stop(task);\n    }\n\n    if (rt->type == NXT_PROCESS_MAIN) {\n        if (rt->pid_file != NULL) {"),
 ("#include <nxt_router.h>","#include <nxt_router.h>\n#include <nxt_access_log.h>")])
sub('src/nxt_router.c',[("    nxt_http_static_buf_freelist_drain();\n\n    nxt_thread_exit(task->thread);","    nxt_http_static_buf_freelist_drain();\n\n    nxt_access_log_engine_exit(task->thread->engine);\n\n    nxt_thread_exit(task->thread);")])
s=rd('src/nxt_router.c'); m=re.search(r'#include <nxt_http.h>\n',s); assert m
s=s[:m.end()]+"#include <nxt_access_log.h>\n"+s[m.end():]; wr('src/nxt_router.c',s)
sub('auto/sources',[("    src/nxt_router_access_log.c \\\n","    src/nxt_router_access_log.c \\\n    src/nxt_access_log_format.c \\\n    src/nxt_access_log_writer.c \\\n")])
s=rd('src/test/nxt_router_access_log_test.c')
s=re.sub(r'nxt_router_access_log_get\(task, router, &(\w)\)',r'nxt_router_access_log_get(task, router, &\1, 0, 0)',s); wr('src/test/nxt_router_access_log_test.c',s)

# --- the access log itself
p='src/nxt_router_access_log.c'; s=rd(p)
def cut(a,b,new,inc=False):
    global s
    i=s.index(a); j=s.index(b,i+1); s=s[:i]+new+s[j:]
s=s.replace("#include <nxt_checked.h>\n","#include <nxt_checked.h>\n#include <nxt_access_log.h>\n",1)
s=s.replace("""    nxt_conf_value_t                *expr;
} nxt_router_access_log_conf_t;
""","""    nxt_conf_value_t                *expr;
    size_t                          buffer;
    nxt_str_t                       overflow;
} nxt_router_access_log_conf_t;
""",1)
cut("typedef struct {\n    nxt_str_t                       text;","/*\n * The writer contract","""/* A record of a request that waits for space in the buffer of the log. */

typedef struct {
    nxt_queue_link_t                link;
    nxt_http_request_t              *request;
    nxt_str_t                       text;
} nxt_router_access_log_wait_t;


#define NXT_ACCESS_LOG_BUFFER  (256 * 1024)


""")
cut("static nxt_int_t nxt_router_access_log_text(nxt_task_t *task,","static void nxt_router_access_log_ready(","""static nxt_int_t nxt_router_access_log_sync(nxt_task_t *task,
    nxt_http_request_t *r, nxt_router_access_log_t *access_log,
    nxt_router_access_log_format_t *format,
    const nxt_access_log_values_t *values);
static nxt_int_t nxt_router_access_log_async(nxt_task_t *task,
    nxt_http_request_t *r, nxt_router_access_log_t *access_log,
    nxt_access_log_ring_t *ring, nxt_router_access_log_format_t *format,
    const nxt_access_log_values_t *values);
""")
s=s.replace("""static void nxt_router_access_log_count_lost(
    nxt_router_access_log_t *access_log);
""","",1)
s=s.replace("""        offsetof(nxt_router_access_log_conf_t, expr),
    },
""","""        offsetof(nxt_router_access_log_conf_t, expr),
    },

    {
        nxt_string("buffer"),
        NXT_CONF_MAP_SIZE,
        offsetof(nxt_router_access_log_conf_t, buffer),
    },

    {
        nxt_string("overflow"),
        NXT_CONF_MAP_STR,
        offsetof(nxt_router_access_log_conf_t, overflow),
    },
""",1)
s=s.replace("    nxt_memzero(&alcf, sizeof(nxt_router_access_log_conf_t));\n","    nxt_memzero(&alcf, sizeof(nxt_router_access_log_conf_t));\n    alcf.buffer = NXT_ACCESS_LOG_BUFFER;\n",1)
s=s.replace("    access_log = nxt_router_access_log_get(task, router, &alcf.path);\n","""    if (alcf.buffer != 0) {
        /* The offset in a ring is a mask of the position. */
        for (size = 16 * 1024; size < alcf.buffer; size *= 2) { /* void */ }

        alcf.buffer = size;
    }

    access_log = nxt_router_access_log_get(task, router, &alcf.path,
                                    alcf.buffer,
                                    nxt_str_eq(&alcf.overflow, "wait", 4));
""",1)
s=s.replace("{\n    nxt_int_t                     ret;\n    nxt_str_t                     str;\n    nxt_router_t                  *router;","{\n    size_t                        size;\n    nxt_int_t                     ret;\n    nxt_str_t                     str;\n    nxt_router_t                  *router;",1)
s=s.replace("""configuration interleave.  The match is on the path string, so two
 * spellings of one file are two logs.  Only the router main thread adds a
 * log.
 */""","""configuration interleave.  The match is on the path string, so two
 * spellings of one file are two logs.  A change of the buffer settings makes
 * a new log too: a whole record is one write in O_APPEND mode, and only a
 * failed write of one log could be mixed with a record of the other.  Only
 * the router main thread adds a log.
 */""",1)
s=s.replace("""nxt_router_access_log_get(nxt_task_t *task, nxt_router_t *router,
    nxt_str_t *path)
{
    nxt_queue_link_t         *lnk;
    nxt_router_access_log_t  *access_log;
""","""nxt_router_access_log_get(nxt_task_t *task, nxt_router_t *router,
    nxt_str_t *path, size_t buffer, nxt_bool_t wait)
{
    nxt_queue_link_t         *lnk;
    nxt_router_access_log_t  *access_log;

    static uint64_t          id;
""",1)
s=s.replace("        if (nxt_strstr_eq(path, &access_log->path)) {","        if (nxt_strstr_eq(path, &access_log->path)\n            && access_log->buffer == buffer && access_log->wait == wait)\n        {",1)
s=s.replace("""    access_log = nxt_malloc(sizeof(nxt_router_access_log_t) + path->length);
""","""    access_log = nxt_zalloc(sizeof(nxt_router_access_log_t) + path->length);
""",1)
s=s.replace("    access_log->torn = 0;\n\n    if (nxt_slow","    access_log->torn = 0;\n    access_log->id = ++id;\n    access_log->buffer = buffer;\n    access_log->wait = wait;\n    access_log->new_fd = (nxt_atomic_uint_t) -1;\n\n    if (nxt_slow",1)
cut("static nxt_router_access_log_format_t *\nnxt_router_access_log_format_create(","/*\n * A format that names a credential header","""static nxt_router_access_log_format_t *
nxt_router_access_log_format_create(nxt_task_t *task, nxt_router_conf_t *rtcf,
    nxt_conf_value_t *value)
{
    uint32_t          i, n, next;
    nxt_str_t         name, str;
    nxt_conf_value_t  *cv;

    static const nxt_str_t  default_format = nxt_string("$remote_addr - - "
        "[$time_local] \\"$request_line\\" $status $body_bytes_sent "
        "\\"$header_referer\\" \\"$header_user_agent\\"");

    if (value == NULL) {
        str = default_format;

        return nxt_access_log_plan_text(rtcf, &str);
    }

    if (nxt_conf_type(value) == NXT_CONF_OBJECT) {
        n = nxt_conf_object_members_count(value);

        for (i = 0, next = 0; i < n; i++) {
            cv = nxt_conf_next_object_member(value, &name, &next);
            nxt_conf_get_string(cv, &str);

            nxt_router_access_log_warn(task, &name, &str);
        }

        return nxt_access_log_plan_object(rtcf, value);
    }

    nxt_conf_get_string(value, &str);

    if (nxt_str_eq(&str, "json", 4)) {
        return nxt_access_log_plan_semconv(rtcf);
    }

    nxt_router_access_log_warn(task, NULL, &str);

    return nxt_access_log_plan_text(rtcf, &str);
}


""")
cut("static void\nnxt_router_access_log_writer(nxt_task_t *task, nxt_http_request_t *r,","/*\n * One critical section for the whole record","""static void
nxt_router_access_log_writer(nxt_task_t *task, nxt_http_request_t *r,
    nxt_router_access_log_t *access_log, nxt_router_access_log_format_t *format)
{
    nxt_int_t                ret;
    nxt_access_log_ring_t    *ring;
    nxt_access_log_values_t  values;

    ret = nxt_access_log_collect(task, r, format, &values);

    if (nxt_slow_path(ret != NXT_OK)) {
        nxt_router_access_log_lost(task, access_log,
                                   "the record could not be built");
        goto close;
    }

    ring = NULL;

    if (nxt_fast_path(access_log->buffer != 0)) {
        ring = nxt_access_log_ring_get(task, access_log);
    }

    if (nxt_fast_path(ring != NULL)) {
        ret = nxt_router_access_log_async(task, r, access_log, ring, format,
                                          &values);
        if (nxt_slow_path(ret == NXT_AGAIN)) {
            return;
        }

    } else {
        ret = nxt_router_access_log_sync(task, r, access_log, format, &values);
    }

    if (nxt_slow_path(ret != NXT_OK)) {
        nxt_router_access_log_lost(task, access_log, "no memory for the record");
    }

close:

    /*
     * nxt_http_request_close_handler() calls this function and returns.  The
     * request is closed here, also when the record fails, for example when a
     * JS format throws.  r->logged is set, so this call does not log again.
     */

    nxt_http_request_close_handler(task, r, r->proto.any);
}


static nxt_int_t
nxt_router_access_log_sync(nxt_task_t *task, nxt_http_request_t *r,
    nxt_router_access_log_t *access_log, nxt_router_access_log_format_t *format,
    const nxt_access_log_values_t *values)
{
    u_char  *p, *end;
    u_char  buf[4096];

    p = buf;

    if (nxt_slow_path(values->bound > sizeof(buf))) {
        p = nxt_mp_nget(r->mem_pool, values->bound);
        if (nxt_slow_path(p == NULL)) {
            return NXT_ERROR;
        }
    }

    end = nxt_access_log_print(task, r, format, values, p);

    nxt_router_access_log_record(task, access_log, p, end - p);

    return NXT_OK;
}


/*
 * The record is printed into the ring.  nxt_access_log_print() gets the bound
 * and not the length, so near a full ring the record is printed aside first.
 */

static nxt_int_t
nxt_router_access_log_async(nxt_task_t *task, nxt_http_request_t *r,
    nxt_router_access_log_t *access_log, nxt_access_log_ring_t *ring,
    nxt_router_access_log_format_t *format,
    const nxt_access_log_values_t *values)
{
    size_t                        marker;
    u_char                        *p, *start;
    nxt_str_t                     text;
    nxt_router_access_log_wait_t  *wait;

    marker = (ring->pending != 0) ? NXT_ACCESS_LOG_MARKER_LEN : 0;

    if (nxt_slow_path(!nxt_queue_is_empty(&ring->waiting))) {
        /* Not before the requests that wait. */
        start = NULL;

    } else {
        start = nxt_access_log_ring_reserve(ring, values->bound + marker);
    }

    if (nxt_fast_path(start != NULL)) {
        p = start;

        if (nxt_slow_path(marker != 0)) {
            p = nxt_access_log_marker(task, format, p, ring->pending);
            ring->pending = 0;
        }

        p = nxt_access_log_print(task, r, format, values, p);

        nxt_access_log_ring_commit(ring, p - start);

        return NXT_OK;
    }

    text.start = nxt_mp_alloc(r->mem_pool, values->bound);
    if (nxt_slow_path(text.start == NULL)) {
        ring->pending++;
        return NXT_ERROR;
    }

    p = nxt_access_log_print(task, r, format, values, text.start);
    text.length = p - text.start;

    if (nxt_queue_is_empty(&ring->waiting)) {
        start = nxt_access_log_ring_reserve(ring, text.length + marker);

        if (start != NULL) {
            p = start;

            if (marker != 0) {
                p = nxt_access_log_marker(task, format, p, ring->pending);
                ring->pending = 0;
            }

            p = nxt_cpymem(p, text.start, text.length);

            nxt_access_log_ring_commit(ring, p - start);

            return NXT_OK;
        }
    }

    if (!access_log->wait
        || nxt_slow_path(text.length + marker > ring->size / 2))
    {
        ring->pending++;
        nxt_router_access_log_lost(task, access_log, "the buffer is full");

        return NXT_OK;
    }

    wait = nxt_mp_alloc(r->mem_pool, sizeof(nxt_router_access_log_wait_t));
    if (nxt_slow_path(wait == NULL)) {
        ring->pending++;
        return NXT_ERROR;
    }

    /*
     * Only this request waits, and with it its connection.  The engine goes
     * on with the others until they come to the log too.
     */

    wait->request = r;
    wait->text = text;
    r->log_waits = 1;

    nxt_queue_insert_tail(&ring->waiting, &wait->link);
    nxt_atomic_store(&ring->nwaiting, nxt_atomic_load(&ring->nwaiting) + 1);

    if (nxt_access_log_ring_wait(ring, text.length) == NXT_OK) {
        nxt_router_access_log_resume(task, ring, NULL);
    }

    return NXT_AGAIN;
}


/* The writer thread has made space in the ring of this engine. */

void
nxt_router_access_log_resume(nxt_task_t *task, void *obj, void *data)
{
    u_char                        *p;
    nxt_queue_t                   done;
    nxt_queue_link_t              *link;
    nxt_http_request_t            *r;
    nxt_access_log_ring_t         *ring;
    nxt_router_access_log_wait_t  *wait;

    ring = obj;

    nxt_queue_init(&done);

    while (!nxt_queue_is_empty(&ring->waiting)) {
        link = nxt_queue_first(&ring->waiting);
        wait = nxt_queue_link_data(link, nxt_router_access_log_wait_t, link);

        p = nxt_access_log_ring_reserve(ring, wait->text.length);

        if (p == NULL) {
            if (nxt_access_log_ring_wait(ring, wait->text.length)
                == NXT_AGAIN)
            {
                break;
            }

            continue;
        }

        nxt_memcpy(p, wait->text.start, wait->text.length);
        nxt_access_log_ring_commit(ring, wait->text.length);

        nxt_queue_remove(link);
        nxt_queue_insert_tail(&done, link);

        nxt_atomic_store(&ring->nwaiting, nxt_atomic_load(&ring->nwaiting) - 1);
    }

    /* The last request can release the log, so the ring is not used here. */

    while (!nxt_queue_is_empty(&done)) {
        link = nxt_queue_first(&done);
        nxt_queue_remove(link);

        wait = nxt_queue_link_data(link, nxt_router_access_log_wait_t, link);
        r = wait->request;

        r->log_waits = 0;

        nxt_http_request_close_handler(&r->task, r, r->proto.any);
    }
}


""")
cut("static nxt_int_t\nnxt_router_access_log_text(nxt_task_t *task,","void\nnxt_router_access_log_open(","")
s=s.replace("static void\nnxt_router_access_log_count_lost(","void\nnxt_router_access_log_count_lost(",1)
s=s.replace("""    if (access_log != NULL) {

        nxt_thread_mutex_destroy(&access_log->mutex);

        if (access_log->fd != -1) {
            nxt_fd_close(access_log->fd);
        }

        nxt_free(access_log);
    }
}
""","""    if (access_log == NULL) {
        return;
    }

    if (access_log->writer) {
        /* The writer thread writes the last records and destroys the log. */
        nxt_access_log_writer_close(access_log);

    } else {
        nxt_router_access_log_destroy(access_log);
    }
}


void
nxt_router_access_log_destroy(nxt_router_access_log_t *access_log)
{
    nxt_thread_mutex_destroy(&access_log->mutex);

    if (access_log->fd != -1) {
        nxt_fd_close(access_log->fd);
    }

    nxt_free(access_log);
}
""",1)
s=s.replace("""    if (access_log->fd != -1) {

        /*
         * Under the mutex no record""","""    if (access_log->writer) {
        /* The writer thread takes the file: no wait for a write here. */

        nxt_access_log_writer_reopen(access_log, msg->fd[0]);
        msg->fd[0] = -1;

        goto done;
    }

    if (access_log->fd != -1) {

        /*
         * Under the mutex no record""",1)
s=s.replace("""    nxt_fd_close(msg->fd[0]);
    msg->fd[0] = -1;

    nxt_router_access_log_release(task, &nxt_router->lock, access_log);
    nxt_mp_release(reopen->mem_pool);
""","""    nxt_fd_close(msg->fd[0]);
    msg->fd[0] = -1;

done:

    nxt_router_access_log_release(task, &nxt_router->lock, access_log);
    nxt_mp_release(reopen->mem_pool);
""",1)
wr(p,s)
