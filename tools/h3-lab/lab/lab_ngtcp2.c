/*
 * HTTP/3 lab backend: ngtcp2 (QUIC transport) and nghttp3 (frames, QPACK).
 * TLS and packet protection come from OpenSSL 3.5+ (libngtcp2_crypto_ossl) or
 * AWS-LC (libngtcp2_crypto_boringssl).
 *
 * One socket, one thread.  Connections are found by the connection ID in a
 * hash table; the timers of all connections are in one binary heap, so the
 * host needs only one timer.  The library does no I/O.
 *
 * Environment: LAB_CC=cubic|reno|bbr, LAB_IDLE_MS (60000): the connection ends
 * after this time without a packet from the client.
 */
#define _GNU_SOURCE
#include "lab.h"

#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <unistd.h>

#include <nghttp3/nghttp3.h>
#include <ngtcp2/ngtcp2.h>
#include <ngtcp2/ngtcp2_crypto.h>
#include <openssl/err.h>
#include <openssl/ssl.h>

#ifdef OPENSSL_IS_AWSLC
#include <ngtcp2/ngtcp2_crypto_boringssl.h>
#else
#include <ngtcp2/ngtcp2_crypto_ossl.h>
#endif

#ifndef UDP_SEGMENT
#define UDP_SEGMENT  103
#endif
#ifndef UDP_GRO
#define UDP_GRO      104
#endif
#define SOL_UDP_      17

#define RX_VEC        16
#define RX_BUF        65536
#define TX_BUF        65536
#define TX_PKTS       44            /* with 1452 bytes it fits in one GSO send */
#define SCID_LEN      16
#define CID_HASH      16384
#define CIDS_MAX      16
#define CHUNK         16384
#define UNACKED_MAX   (1 << 20)     /* of one answer */

typedef struct conn_s    conn_t;
typedef lab_stream_t     stream_t;

/* A part of an answer, until the client has it. */
typedef struct chunk_s {
    struct chunk_s  *next;
    size_t          len, acked;
    uint8_t         data[CHUNK];
} chunk_t;

typedef struct cid_s {
    struct cid_s  *next;
    conn_t        *c;
    uint8_t       len, data[NGTCP2_MAX_CIDLEN];
} cid_t;

struct lab_stream_s {
    conn_t        *c;
    int64_t       id;
    stream_t      *prev, *next;
    lab_req_t     *req;
    size_t        path_size;
    size_t        left;
    char          clen[24];

    /* conf.app */
    void          *app;
    chunk_t       *chunks, **clast;
    size_t        unacked;
    uint8_t       ended;                    /* the client has sent all */
    uint8_t       blocked;                  /* nghttp3 waits for data */
    uint8_t       stop, stopped;            /* LAB_STOP_ */
    uint64_t      error;
};

struct conn_s {
    ngtcp2_conn             *q;
    nghttp3_conn            *h3;
    SSL                     *ssl;
#ifndef OPENSSL_IS_AWSLC
    ngtcp2_crypto_ossl_ctx  *octx;
#endif
    ngtcp2_crypto_conn_ref  ref;
    lab_srv_t               *srv;
    stream_t                *streams;
    conn_t                  *prev, *next;       /* all connections */
    conn_t                  *dnext;             /* to write */
    uint64_t                expiry;
    uint64_t                last_call;          /* the time of the last GOAWAY */
    int                     hpos;               /* in the heap, -1 if not */
    uint8_t                 dirty;
    uint8_t                 stops;              /* streams with a new stop */
};

struct lab_srv_s {
    lab_conf_t          conf;
    lab_stats_t         st;
    SSL_CTX             *ctx;
    struct sockaddr_in  local;
    conn_t              *conns;
    conn_t              *dirty, **dtail;
    conn_t              **heap;
    int                 nheap, aheap;
    int                 draining;
    ngtcp2_cc_algo      cc;
    uint64_t            idle;
    uint8_t             secret[32];
    uint8_t             rnd[4096];
    size_t              nrnd;

    size_t              tx_len, tx_gso;         /* blocked by EAGAIN */
    struct sockaddr_in  tx_to;

    struct mmsghdr      mm[RX_VEC];
    struct iovec        iov[RX_VEC];
    struct sockaddr_in  from[RX_VEC];
    union { char b[64]; struct cmsghdr h; } ctl[RX_VEC];
    uint8_t             *rx, *tx;
    cid_t               *cids[CID_HASH];
};


/* Random bytes: a pool, so one connection does not cost many syscalls. */

static void
rnd(lab_srv_t *s, void *p, size_t n)
{
    if (s->nrnd < n) {
        if (getrandom(s->rnd, sizeof(s->rnd), 0) != (ssize_t) sizeof(s->rnd)) {
            abort();
        }
        s->nrnd = sizeof(s->rnd);
    }
    s->nrnd -= n;
    memcpy(p, s->rnd + s->nrnd, n);
}


/* A connection ID: random, but with several workers byte 0 is the worker. */

static void
rnd_cid(lab_srv_t *s, uint8_t *p, size_t n)
{
    rnd(s, p, n);
    if (s->conf.workers > 1) {
        p[0] = s->conf.worker;
    }
}


/* The timer heap. */

static void
heap_set(lab_srv_t *s, int i, conn_t *c)
{
    s->heap[i] = c;
    c->hpos = i;
}

static void
heap_fix(lab_srv_t *s, int i)
{
    int     k;
    conn_t  *c = s->heap[i];

    while (i > 0 && s->heap[(i - 1) / 2]->expiry > c->expiry) {
        heap_set(s, i, s->heap[(i - 1) / 2]);
        i = (i - 1) / 2;
    }
    for ( ;; ) {
        k = 2 * i + 1;
        if (k >= s->nheap) {
            break;
        }
        if (k + 1 < s->nheap && s->heap[k + 1]->expiry < s->heap[k]->expiry) {
            k++;
        }
        if (s->heap[k]->expiry >= c->expiry) {
            break;
        }
        heap_set(s, i, s->heap[k]);
        i = k;
    }
    heap_set(s, i, c);
}

static int
heap_add(lab_srv_t *s, conn_t *c)
{
    conn_t  **h;

    if (s->nheap == s->aheap) {
        h = realloc(s->heap, (s->aheap * 2 + 64) * sizeof(*h));
        if (h == NULL) {
            return -1;
        }
        s->heap = h;
        s->aheap = s->aheap * 2 + 64;
    }
    heap_set(s, s->nheap++, c);
    heap_fix(s, c->hpos);
    return 0;
}

static void
heap_del(lab_srv_t *s, conn_t *c)
{
    int     i = c->hpos;
    conn_t  *last;

    if (i < 0) {
        return;
    }
    c->hpos = -1;
    last = s->heap[--s->nheap];
    if (last != c) {
        heap_set(s, i, last);
        heap_fix(s, i);
    }
}

static void
rearm(conn_t *c)
{
    uint64_t  e = ngtcp2_conn_get_expiry(c->q);

    if (e > c->last_call) {
        e = c->last_call;
    }
    if (e != c->expiry) {
        c->expiry = e;
        heap_fix(c->srv, c->hpos);
    }
}


/* Connection IDs. */

static unsigned
cid_hash(const uint8_t *p, size_t n)
{
    uint64_t  h = 0xcbf29ce484222325u;

    while (n--) {
        h = (h ^ *p++) * 0x100000001b3u;
    }
    return (h ^ (h >> 29)) & (CID_HASH - 1);
}

static conn_t *
cid_find(lab_srv_t *s, const uint8_t *p, size_t n)
{
    cid_t  *e;

    for (e = s->cids[cid_hash(p, n)]; e != NULL; e = e->next) {
        if (e->len == n && memcmp(e->data, p, n) == 0) {
            return e->c;
        }
    }
    return NULL;
}

static int
cid_add(conn_t *c, const ngtcp2_cid *cid)
{
    cid_t  *e = malloc(sizeof(*e)), **b;

    if (e == NULL) {
        return -1;
    }
    e->c = c;
    e->len = cid->datalen;
    memcpy(e->data, cid->data, cid->datalen);
    b = &c->srv->cids[cid_hash(cid->data, cid->datalen)];
    e->next = *b;
    *b = e;
    return 0;
}

static void
cid_del(conn_t *c, const ngtcp2_cid *cid)
{
    cid_t  *e, **b;

    for (b = &c->srv->cids[cid_hash(cid->data, cid->datalen)]; (e = *b);
         b = &e->next)
    {
        if (e->c == c && e->len == cid->datalen
            && memcmp(e->data, cid->data, e->len) == 0)
        {
            *b = e->next;
            free(e);
            return;
        }
    }
}


static void
mark(conn_t *c)
{
    lab_srv_t  *s = c->srv;

    if (!c->dirty) {
        c->dirty = 1;
        c->dnext = NULL;
        *s->dtail = c;
        s->dtail = &c->dnext;
    }
}


/*
 * GOAWAY in two steps, RFC 9114, 5.2.  The first one has the largest ID: the
 * client opens no more requests here.  The second one, when the requests that
 * were on the way have come, has the real one, and later requests are refused.
 * nghttp3 knows when all others are answered, see conn_write().
 */

static void
goaway(conn_t *c)
{
    (void) nghttp3_conn_submit_shutdown_notice(c->h3);
    c->last_call = lab_now() + 2 * ngtcp2_conn_get_pto(c->q);
    mark(c);
}


/* HTTP/3 callbacks. */

static stream_t *
stream_new(conn_t *c, int64_t id)
{
    stream_t  *st = calloc(1, sizeof(*st));

    if (st != NULL) {
        st->c = c;
        st->id = id;
        st->clast = &st->chunks;
        st->next = c->streams;
        if (st->next != NULL) {
            st->next->prev = st;
        }
        c->streams = st;
    }
    return st;
}

static void
stream_gone(stream_t *st)
{
    void  *app = st->app;

    if (app != NULL) {
        st->app = NULL;
        st->c->srv->conf.app->gone(app);
    }
}

static void
stream_free(stream_t *st)
{
    chunk_t  *k;

    stream_gone(st);
    while ((k = st->chunks) != NULL) {
        st->chunks = k->next;
        free(k);
    }
    if (st->req != NULL) {
        st->req->dead = 1;
        st->req->stream = NULL;
    }
    if (st->prev != NULL) {
        st->prev->next = st->next;
    } else {
        st->c->streams = st->next;
    }
    if (st->next != NULL) {
        st->next->prev = st->prev;
    }
    free(st);
}

static void
stream_stop(stream_t *st, int what, uint64_t error)
{
    st->stop |= what;
    st->error = error;
    st->c->stops = 1;
    mark(st->c);
}

/* Not from a callback of nghttp3, so it waits for conn_write(). */

static void
conn_stops(conn_t *c)
{
    int       what;
    stream_t  *st;

    c->stops = 0;
    for (st = c->streams; st != NULL; st = st->next) {
        what = st->stop & ~st->stopped;
        st->stopped |= what;
        if (what & LAB_STOP_WRITE) {
            nghttp3_conn_shutdown_stream_write(c->h3, st->id);
            (void) ngtcp2_conn_shutdown_stream_write(c->q, 0, st->id, st->error);
        }
        if (what & LAB_STOP_READ) {
            (void) nghttp3_conn_shutdown_stream_read(c->h3, st->id);
            (void) ngtcp2_conn_shutdown_stream_read(c->q, 0, st->id, st->error);
        }
    }
}

static int
h3_begin_headers(nghttp3_conn *h3, int64_t id, void *u, void *su)
{
    conn_t    *c = u;
    stream_t  *st = stream_new(c, id);

    (void) su;
    if (st == NULL) {
        return NGHTTP3_ERR_CALLBACK_FAILURE;
    }
    nghttp3_conn_set_stream_user_data(h3, id, st);
    if (c->srv->conf.app != NULL) {
        c->srv->st.reqs++;
        st->app = c->srv->conf.app->begin(st,
                                          ngtcp2_conn_get_path(c->q)->remote.addr);
        if (st->app == NULL) {
            stream_stop(st, LAB_STOP_READ | LAB_STOP_WRITE,
                        NGHTTP3_H3_REQUEST_REJECTED);
        }
    }
    return 0;
}

static int
h3_recv_header(nghttp3_conn *h3, int64_t id, int32_t token, nghttp3_rcbuf *name,
    nghttp3_rcbuf *value, uint8_t flags, void *u, void *su)
{
    stream_t     *st = su;
    nghttp3_vec  v;

    conn_t       *c = u;
    lab_field_t  f;

    (void) h3; (void) id; (void) flags;
    if (c->srv->conf.app != NULL) {
        if (st == NULL || st->app == NULL) {
            return 0;
        }
        v = nghttp3_rcbuf_get_buf(name);
        f.name = v.base;
        f.nlen = v.len;
        v = nghttp3_rcbuf_get_buf(value);
        f.value = v.base;
        f.vlen = v.len;
        return c->srv->conf.app->field(st->app, &f) == 0
               ? 0 : NGHTTP3_ERR_CALLBACK_FAILURE;
    }
    if (token == NGHTTP3_QPACK_TOKEN__PATH && st != NULL) {
        v = nghttp3_rcbuf_get_buf(value);
        st->path_size = lab_parse_size(v.base, v.len);
    }
    return 0;
}

static int
h3_end_headers(nghttp3_conn *h3, int64_t id, int fin, void *u, void *su)
{
    conn_t     *c = u;
    stream_t   *st = su;
    lab_req_t  *r;

    (void) h3; (void) id;
    if (c->srv->conf.app != NULL) {
        if (st != NULL && st->app != NULL) {
            st->ended = fin != 0;
            c->srv->conf.app->fields_done(st->app, fin);
        }
        return 0;
    }
    r = calloc(1, sizeof(*r));
    if (r == NULL || st == NULL) {
        free(r);
        return NGHTTP3_ERR_CALLBACK_FAILURE;
    }
    r->size = st->path_size;
    r->t0 = lab_now();
    r->stream = st;
    st->req = r;
    c->srv->st.reqs++;
    c->srv->conf.on_request(c->srv->conf.arg, r);
    return 0;
}

static void
consumed(conn_t *c, int64_t id, size_t n)
{
    ngtcp2_conn_extend_max_stream_offset(c->q, id, n);
    ngtcp2_conn_extend_max_offset(c->q, n);
}

static int
h3_recv_data(nghttp3_conn *h3, int64_t id, const uint8_t *p, size_t n, void *u,
    void *su)
{
    conn_t    *c = u;
    stream_t  *st = su;

    (void) h3;
    if (st != NULL && st->app != NULL) {
        c->srv->conf.app->data(st->app, p, n);
        return 0;
    }
    consumed(u, id, n);
    return 0;
}

static int
h3_end_stream(nghttp3_conn *h3, int64_t id, void *u, void *su)
{
    conn_t    *c = u;
    stream_t  *st = su;

    (void) h3; (void) id;
    if (st != NULL && st->app != NULL && !st->ended) {
        st->ended = 1;
        c->srv->conf.app->end(st->app);
    }
    return 0;
}

static int
h3_acked(nghttp3_conn *h3, int64_t id, uint64_t n, void *u, void *su)
{
    size_t    m;
    chunk_t   *k;
    stream_t  *st = su;

    (void) u;
    if (st == NULL) {
        return 0;
    }
    while (n != 0 && (k = st->chunks) != NULL) {
        m = k->len - k->acked;
        m = n < m ? n : m;
        k->acked += m;
        st->unacked -= m;
        n -= m;
        if (k->acked != k->len) {
            break;
        }
        st->chunks = k->next;
        if (k->next == NULL) {
            st->clast = &st->chunks;
        }
        free(k);
    }
    if (st->blocked && st->unacked < UNACKED_MAX) {
        st->blocked = 0;
        (void) nghttp3_conn_resume_stream(h3, id);
    }
    return 0;
}

static int
h3_deferred_consume(nghttp3_conn *h3, int64_t id, size_t n, void *u, void *su)
{
    (void) h3; (void) su;
    consumed(u, id, n);
    return 0;
}

static int
h3_stream_close(nghttp3_conn *h3, int64_t id, uint64_t err, void *u, void *su)
{
    (void) h3; (void) id; (void) err; (void) u;
    if (su != NULL) {
        stream_free(su);
    }
    return 0;
}

static int
h3_stop_sending(nghttp3_conn *h3, int64_t id, uint64_t err, void *u, void *su)
{
    conn_t  *c = u;

    (void) h3; (void) su;
    return ngtcp2_conn_shutdown_stream_read(c->q, 0, id, err) == 0
           ? 0 : NGHTTP3_ERR_CALLBACK_FAILURE;
}

static int
h3_reset_stream(nghttp3_conn *h3, int64_t id, uint64_t err, void *u, void *su)
{
    conn_t  *c = u;

    (void) h3; (void) su;
    return ngtcp2_conn_shutdown_stream_write(c->q, 0, id, err) == 0
           ? 0 : NGHTTP3_ERR_CALLBACK_FAILURE;
}

static nghttp3_ssize
h3_read_body(nghttp3_conn *h3, int64_t id, nghttp3_vec *vec, size_t cnt,
    uint32_t *flags, void *u, void *su)
{
    int       eof = 0;
    size_t    n;
    chunk_t   *k;
    conn_t    *c = u;
    stream_t  *st = su;

    (void) h3; (void) id; (void) cnt;
    if (c->srv->conf.app != NULL) {
        if (st->app == NULL || st->unacked >= UNACKED_MAX) {
            st->blocked = 1;
            return NGHTTP3_ERR_WOULDBLOCK;
        }
        k = malloc(sizeof(*k));
        if (k == NULL) {
            return NGHTTP3_ERR_CALLBACK_FAILURE;
        }
        n = c->srv->conf.app->read(st->app, k->data, CHUNK, &eof);
        if (eof) {
            *flags |= NGHTTP3_DATA_FLAG_EOF;
        }
        if (n == 0) {
            free(k);
            if (!eof) {
                st->blocked = 1;
                return NGHTTP3_ERR_WOULDBLOCK;
            }
            return 0;
        }
        k->next = NULL;
        k->len = n;
        k->acked = 0;
        *st->clast = k;
        st->clast = &k->next;
        st->unacked += n;
        vec[0].base = k->data;
        vec[0].len = n;
        return 1;
    }
    /* The memory never moves, so the library may keep the pointer until the
       peer acknowledges the data. */
    vec[0].base = lab_body;
    vec[0].len = st->left;
    st->left = 0;
    *flags |= NGHTTP3_DATA_FLAG_EOF;
    return 1;
}

static const nghttp3_callbacks  h3_cb = {
    .begin_headers = h3_begin_headers,
    .recv_header = h3_recv_header,
    .end_headers = h3_end_headers,
    .recv_data = h3_recv_data,
    .deferred_consume = h3_deferred_consume,
    .end_stream = h3_end_stream,
    .acked_stream_data = h3_acked,
    .stream_close = h3_stream_close,
    .stop_sending = h3_stop_sending,
    .reset_stream = h3_reset_stream,
};


/* QUIC callbacks. */

static ngtcp2_conn *
q_get_conn(ngtcp2_crypto_conn_ref *ref)
{
    return ((conn_t *) ref->user_data)->q;
}

static void
q_rand(uint8_t *dest, size_t n, const ngtcp2_rand_ctx *ctx)
{
    rnd(ctx->native_handle, dest, n);
}

static int
q_new_cid(ngtcp2_conn *q, ngtcp2_cid *cid, ngtcp2_stateless_reset_token *token,
    size_t len, void *u)
{
    conn_t  *c = u;

    (void) q;
    cid->datalen = len;
    rnd_cid(c->srv, cid->data, len);
    if (ngtcp2_crypto_generate_stateless_reset_token(token->data,
            c->srv->secret, sizeof(c->srv->secret), cid) != 0
        || cid_add(c, cid) != 0)
    {
        return NGTCP2_ERR_CALLBACK_FAILURE;
    }
    return 0;
}

static int
q_remove_cid(ngtcp2_conn *q, const ngtcp2_cid *cid, void *u)
{
    (void) q;
    cid_del(u, cid);
    return 0;
}

static int
q_recv_tx_key(ngtcp2_conn *q, ngtcp2_encryption_level level, void *u)
{
    conn_t            *c = u;
    int64_t           ctl, enc, dec;
    nghttp3_settings  set;

    if (level != NGTCP2_ENCRYPTION_LEVEL_1RTT) {
        return 0;
    }
    nghttp3_settings_default(&set);
    set.qpack_max_dtable_capacity = 4096;
    set.qpack_blocked_streams = 100;
    if (nghttp3_conn_server_new(&c->h3, &h3_cb, &set, NULL, c) != 0) {
        return NGTCP2_ERR_CALLBACK_FAILURE;
    }
    nghttp3_conn_set_max_client_streams_bidi(c->h3, 100);
    if (ngtcp2_conn_open_uni_stream(q, &ctl, NULL) != 0
        || ngtcp2_conn_open_uni_stream(q, &enc, NULL) != 0
        || ngtcp2_conn_open_uni_stream(q, &dec, NULL) != 0
        || nghttp3_conn_bind_control_stream(c->h3, ctl) != 0
        || nghttp3_conn_bind_qpack_streams(c->h3, enc, dec) != 0)
    {
        return NGTCP2_ERR_CALLBACK_FAILURE;
    }
    if (c->srv->draining) {
        goaway(c);
    }
    return 0;
}

static int
q_recv_stream_data(ngtcp2_conn *q, uint32_t flags, int64_t id, uint64_t off,
    const uint8_t *p, size_t n, void *u, void *su)
{
    conn_t         *c = u;
    nghttp3_ssize  r;

    (void) q; (void) off; (void) su;
    if (c->h3 == NULL) {
        return NGTCP2_ERR_CALLBACK_FAILURE;
    }
    r = nghttp3_conn_read_stream2(c->h3, id, p, n,
                                  flags & NGTCP2_STREAM_DATA_FLAG_FIN,
                                  ngtcp2_conn_get_timestamp(q));
    if (r < 0) {
        return NGTCP2_ERR_CALLBACK_FAILURE;
    }
    consumed(c, id, r);
    return 0;
}

static int
q_acked(ngtcp2_conn *q, int64_t id, uint64_t off, uint64_t n, void *u, void *su)
{
    conn_t  *c = u;

    (void) q; (void) off; (void) su;
    return c->h3 != NULL && nghttp3_conn_add_ack_offset(c->h3, id, n) != 0
           ? NGTCP2_ERR_CALLBACK_FAILURE : 0;
}

static int
q_stream_close(ngtcp2_conn *q, uint32_t flags, int64_t id, uint64_t err,
    void *u, void *su)
{
    int     r;
    conn_t  *c = u;

    (void) su;
    if (c->h3 != NULL) {
        if (!(flags & NGTCP2_STREAM_CLOSE_FLAG_APP_ERROR_CODE_SET)) {
            err = NGHTTP3_H3_NO_ERROR;
        }
        r = nghttp3_conn_close_stream(c->h3, id, err);
        if (r != 0 && r != NGHTTP3_ERR_STREAM_NOT_FOUND) {
            return NGTCP2_ERR_CALLBACK_FAILURE;
        }
    }
    if ((id & 3) == 0) {
        ngtcp2_conn_extend_max_streams_bidi(q, 1);
    }
    return 0;
}

static int
q_max_streams(ngtcp2_conn *q, uint64_t max, void *u)
{
    conn_t  *c = u;

    (void) q;
    if (c->h3 != NULL) {
        nghttp3_conn_set_max_client_streams_bidi(c->h3, max);
    }
    return 0;
}

static int
q_max_stream_data(ngtcp2_conn *q, int64_t id, uint64_t max, void *u, void *su)
{
    conn_t  *c = u;

    (void) q; (void) max; (void) su;
    return c->h3 != NULL && nghttp3_conn_unblock_stream(c->h3, id) != 0
           ? NGTCP2_ERR_CALLBACK_FAILURE : 0;
}

/* The client gives up the request or does not want the answer. */

static void
stream_cancel(conn_t *c, int64_t id, int answer)
{
    stream_t  *st;

    if (c->h3 == NULL || (id & 3) != 0) {
        return;
    }
    st = nghttp3_conn_get_stream_user_data(c->h3, id);
    if (st != NULL && st->app != NULL && (answer || !st->ended)) {
        stream_gone(st);
        stream_stop(st, LAB_STOP_READ | LAB_STOP_WRITE,
                    NGHTTP3_H3_REQUEST_CANCELLED);
    }
}

static int
q_stream_reset(ngtcp2_conn *q, int64_t id, uint64_t fin, uint64_t err, void *u,
    void *su)
{
    conn_t  *c = u;

    (void) q; (void) fin; (void) err; (void) su;
    stream_cancel(c, id, 0);
    return c->h3 != NULL && nghttp3_conn_shutdown_stream_read(c->h3, id) != 0
           ? NGTCP2_ERR_CALLBACK_FAILURE : 0;
}

static int
q_stop_sending(ngtcp2_conn *q, int64_t id, uint64_t err, void *u, void *su)
{
    stream_cancel(u, id, 1);
    return q_stream_reset(q, id, 0, err, u, su);
}

static const ngtcp2_callbacks  q_cb = {
    .recv_client_initial = ngtcp2_crypto_recv_client_initial_cb,
    .recv_crypto_data = ngtcp2_crypto_recv_crypto_data_cb,
    .encrypt = ngtcp2_crypto_encrypt_cb,
    .decrypt = ngtcp2_crypto_decrypt_cb,
    .hp_mask = ngtcp2_crypto_hp_mask_cb,
    .recv_stream_data = q_recv_stream_data,
    .acked_stream_data_offset = q_acked,
    .stream_close = q_stream_close,
    .rand = q_rand,
    .get_new_connection_id2 = q_new_cid,
    .remove_connection_id = q_remove_cid,
    .update_key = ngtcp2_crypto_update_key_cb,
    .stream_reset = q_stream_reset,
    .stream_stop_sending = q_stop_sending,
    .extend_max_remote_streams_bidi = q_max_streams,
    .extend_max_stream_data = q_max_stream_data,
    .delete_crypto_aead_ctx = ngtcp2_crypto_delete_crypto_aead_ctx_cb,
    .delete_crypto_cipher_ctx = ngtcp2_crypto_delete_crypto_cipher_ctx_cb,
    .get_path_challenge_data2 = ngtcp2_crypto_get_path_challenge_data2_cb,
    .version_negotiation = ngtcp2_crypto_version_negotiation_cb,
    .recv_tx_key = q_recv_tx_key,
};


/* Connections. */

static void
conn_free(conn_t *c)
{
    size_t      i, n;
    conn_t      **p;
    ngtcp2_cid  *ids, odcid;
    lab_srv_t   *s = c->srv;

    if (c->q != NULL) {
        n = ngtcp2_conn_get_scid(c->q, NULL);
        ids = malloc((n + 1) * sizeof(*ids));
        if (ids != NULL) {
            n = ngtcp2_conn_get_scid(c->q, ids);
            for (i = 0; i < n; i++) {
                cid_del(c, &ids[i]);
            }
            free(ids);
        }
        odcid = *ngtcp2_conn_get_client_initial_dcid(c->q);
        cid_del(c, &odcid);
    }
    while (c->streams != NULL) {
        stream_free(c->streams);
    }
    nghttp3_conn_del(c->h3);
    if (c->ssl != NULL) {
        SSL_set_app_data(c->ssl, NULL);
    }
#ifndef OPENSSL_IS_AWSLC
    ngtcp2_crypto_ossl_ctx_del(c->octx);
#endif
    SSL_free(c->ssl);
    ngtcp2_conn_del(c->q);

    if (c->dirty) {
        for (p = &s->dirty; *p != c; p = &(*p)->dnext) { /* void */ }
        *p = c->dnext;
        if (s->dtail == &c->dnext) {
            s->dtail = p;
        }
    }
    heap_del(s, c);
    if (c->prev != NULL) {
        c->prev->next = c->next;
    } else {
        s->conns = c->next;
    }
    if (c->next != NULL) {
        c->next->prev = c->prev;
    }
    s->st.conns_now--;
    free(c);
}

static conn_t *
conn_new(lab_srv_t *s, const ngtcp2_pkt_hd *hd, const ngtcp2_path *path,
    uint64_t now)
{
    void                     *native;
    conn_t                   *c;
    ngtcp2_cid               scid;
    ngtcp2_settings          set;
    ngtcp2_transport_params  tp;

    c = calloc(1, sizeof(*c));
    if (c == NULL) {
        return NULL;
    }
    c->srv = s;
    c->expiry = LAB_NEVER;
    c->last_call = LAB_NEVER;
    c->hpos = -1;
    c->next = s->conns;
    if (c->next != NULL) {
        c->next->prev = c;
    }
    s->conns = c;
    s->st.conns++;
    s->st.conns_now++;
    if (heap_add(s, c) != 0) {
        goto fail;
    }

    scid.datalen = SCID_LEN;
    rnd_cid(s, scid.data, SCID_LEN);

    ngtcp2_settings_default(&set);
    set.initial_ts = now;
    set.cc_algo = s->cc;
    set.rand_ctx.native_handle = s;

    ngtcp2_transport_params_default(&tp);
    tp.initial_max_stream_data_bidi_remote = 256 << 10;
    tp.initial_max_stream_data_uni = 256 << 10;
    tp.initial_max_data = 1 << 20;
    tp.initial_max_streams_bidi = 100;
    tp.initial_max_streams_uni = 3;
    tp.max_idle_timeout = s->idle;
    tp.active_connection_id_limit = 7;
    tp.stateless_reset_token_present = 1;
    tp.original_dcid = hd->dcid;
    tp.original_dcid_present = 1;
    if (ngtcp2_crypto_generate_stateless_reset_token(tp.stateless_reset_token,
            s->secret, sizeof(s->secret), &scid) != 0
        || ngtcp2_conn_server_new(&c->q, &hd->scid, &scid, path, hd->version,
                                  &q_cb, &set, &tp, NULL, c) != 0)
    {
        goto fail;
    }

    c->ssl = SSL_new(s->ctx);
    if (c->ssl == NULL) {
        goto fail;
    }
    c->ref.get_conn = q_get_conn;
    c->ref.user_data = c;
    SSL_set_app_data(c->ssl, &c->ref);
    SSL_set_accept_state(c->ssl);
#ifdef OPENSSL_IS_AWSLC
    native = c->ssl;
#else
    if (ngtcp2_crypto_ossl_ctx_new(&c->octx, c->ssl) != 0
        || ngtcp2_crypto_ossl_configure_server_session(c->ssl) != 0)
    {
        goto fail;
    }
    native = c->octx;
#endif
    ngtcp2_conn_set_tls_native_handle(c->q, native);

    if (cid_add(c, &scid) != 0 || cid_add(c, &hd->dcid) != 0) {
        goto fail;
    }
    return c;

fail:

    conn_free(c);
    return NULL;
}


/* Output. */

/* 0: sent or dropped, 1: the socket is full, the data stays in s->tx. */

static int
send_tx(lab_srv_t *s, const struct sockaddr_in *to, size_t len, size_t gso)
{
    size_t         off, n;
    ssize_t        r;
    uint16_t       v;
    struct iovec   iov;
    struct msghdr  m;
    union {
        char            b[CMSG_SPACE(sizeof(uint16_t))];
        struct cmsghdr  h;
    } ctl;

    for (off = 0; off < len; off += n) {
        n = len - off;
        memset(&m, 0, sizeof(m));
        m.msg_name = (void *) to;
        m.msg_namelen = sizeof(*to);
        m.msg_iov = &iov;
        m.msg_iovlen = 1;

        if (n > gso) {
            if (s->conf.gso) {
                memset(&ctl, 0, sizeof(ctl));
                m.msg_control = ctl.b;
                m.msg_controllen = sizeof(ctl.b);
                ctl.h.cmsg_level = SOL_UDP_;
                ctl.h.cmsg_type = UDP_SEGMENT;
                ctl.h.cmsg_len = CMSG_LEN(sizeof(v));
                v = gso;
                memcpy(CMSG_DATA(&ctl.h), &v, sizeof(v));
            } else {
                n = gso;
            }
        }
        iov.iov_base = s->tx + off;
        iov.iov_len = n;
        do {
            r = sendmsg(s->conf.fd, &m, 0);
        } while (r == -1 && errno == EINTR);

        if (r == -1 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            s->st.tx_blocked++;
            memmove(s->tx, s->tx + off, len - off);
            s->tx_len = len - off;
            s->tx_gso = gso;
            s->tx_to = *to;
            return 1;
        }
        /* Another error is a lost packet for QUIC. */
        s->st.tx_calls++;
        s->st.tx_dgrams += (n + gso - 1) / gso;
    }
    return 0;
}

static ngtcp2_ssize
write_pkt(ngtcp2_conn *q, ngtcp2_path *path, ngtcp2_pkt_info *pi, uint8_t *dest,
    size_t len, ngtcp2_tstamp ts, void *u)
{
    int            fin;
    conn_t         *c = u;
    int64_t        id;
    uint32_t       flags;
    nghttp3_vec    vec[16];
    ngtcp2_ssize   n, taken;
    nghttp3_ssize  cnt;

    for ( ;; ) {
        id = -1;
        fin = 0;
        cnt = 0;
        if (c->h3 != NULL && ngtcp2_conn_get_max_data_left(q) != 0) {
            cnt = nghttp3_conn_writev_stream(c->h3, &id, &fin, vec, 16);
            if (cnt < 0) {
                return NGTCP2_ERR_CALLBACK_FAILURE;
            }
        }
        flags = NGTCP2_WRITE_STREAM_FLAG_MORE | NGTCP2_WRITE_STREAM_FLAG_PADDING;
        if (fin) {
            flags |= NGTCP2_WRITE_STREAM_FLAG_FIN;
        }
        n = ngtcp2_conn_writev_stream(q, path, pi, dest, len, &taken, flags, id,
                                      (ngtcp2_vec *) vec, cnt, ts);
        if (n < 0) {
            switch (n) {
            case NGTCP2_ERR_STREAM_DATA_BLOCKED:
                nghttp3_conn_block_stream(c->h3, id);
                continue;
            case NGTCP2_ERR_STREAM_SHUT_WR:
                nghttp3_conn_shutdown_stream_write(c->h3, id);
                continue;
            case NGTCP2_ERR_WRITE_MORE:
                if (nghttp3_conn_add_write_offset(c->h3, id, taken) != 0) {
                    return NGTCP2_ERR_CALLBACK_FAILURE;
                }
                continue;
            }
            return n;
        }
        if (taken >= 0
            && nghttp3_conn_add_write_offset(c->h3, id, taken) != 0)
        {
            return NGTCP2_ERR_CALLBACK_FAILURE;
        }
        return n;
    }
}

static void  conn_close(conn_t *c, int err);

/* -1: the connection is gone, 1: the socket is full. */

static int
conn_write(conn_t *c)
{
    int                  r;
    size_t               gso;
    lab_srv_t            *s = c->srv;
    ngtcp2_ssize         n;
    ngtcp2_pkt_info      pi;
    ngtcp2_path_storage  ps;

    if (c->stops) {
        conn_stops(c);
    }
    ngtcp2_path_storage_zero(&ps);
    n = ngtcp2_conn_write_aggregate_pkt2(c->q, &ps.path, &pi, s->tx, TX_BUF,
                                         &gso, write_pkt, TX_PKTS, lab_now());
    if (n < 0) {
        conn_free(c);
        return -1;
    }
    rearm(c);
    r = 0;
    if (n != 0) {
        r = send_tx(s, (struct sockaddr_in *) ps.path.remote.addr, n, gso);
    }
    if (s->draining && c->h3 != NULL && nghttp3_conn_is_drained2(c->h3)) {
        if (r != 0) {
            mark(c);
            return r;
        }
        conn_close(c, 0);
        return -1;
    }
    return r;
}

static void
write_all(lab_srv_t *s)
{
    conn_t  *c;

    while (s->tx_len == 0 && (c = s->dirty) != NULL) {
        s->dirty = c->dnext;
        if (s->dirty == NULL) {
            s->dtail = &s->dirty;
        }
        c->dirty = 0;
        (void) conn_write(c);
    }
}

static void
conn_close(conn_t *c, int err)
{
    lab_srv_t            *s = c->srv;
    ngtcp2_ccerr         e;
    ngtcp2_ssize         n;
    ngtcp2_pkt_info      pi;
    ngtcp2_path_storage  ps;

    if (err != NGTCP2_ERR_DRAINING && err != NGTCP2_ERR_IDLE_CLOSE
        && err != NGTCP2_ERR_DROP_CONN && s->tx_len == 0)
    {
        if (err == 0) {
            ngtcp2_ccerr_set_application_error(&e, NGHTTP3_H3_NO_ERROR, NULL, 0);
        } else if (err == NGTCP2_ERR_CRYPTO) {
            ngtcp2_ccerr_set_tls_alert(&e, ngtcp2_conn_get_tls_alert(c->q),
                                       NULL, 0);
        } else {
            ngtcp2_ccerr_set_liberr(&e, err, NULL, 0);
        }
        ngtcp2_path_storage_zero(&ps);
        n = ngtcp2_conn_write_connection_close(c->q, &ps.path, &pi, s->tx, 1452,
                                               &e, lab_now());
        if (n > 0) {
            (void) send_tx(s, (struct sockaddr_in *) ps.path.remote.addr, n, n);
            s->tx_len = 0;
        }
    }
    conn_free(c);
}


/* Input. */

static void
input(lab_srv_t *s, const uint8_t *p, size_t len, struct sockaddr_in *from,
    uint64_t now)
{
    int                 r;
    conn_t              *c;
    ngtcp2_path         path;
    ngtcp2_pkt_hd       hd;
    ngtcp2_pkt_info     pi = { 0 };
    ngtcp2_version_cid  vc;

    if (ngtcp2_pkt_decode_version_cid(&vc, p, len, SCID_LEN) != 0) {
        return;
    }
    memset(&path, 0, sizeof(path));
    path.local.addr = (ngtcp2_sockaddr *) &s->local;
    path.local.addrlen = sizeof(s->local);
    path.remote.addr = (ngtcp2_sockaddr *) from;
    path.remote.addrlen = sizeof(*from);

    c = cid_find(s, vc.dcid, vc.dcidlen);
    if (c == NULL) {
        if (ngtcp2_accept(&hd, p, len) != 0) {
            /* Not a first packet.  Is it from a connection of another one? */
            if (s->conf.workers > 1 && vc.dcidlen == SCID_LEN
                && vc.dcid[0] != s->conf.worker
                && vc.dcid[0] < s->conf.workers)
            {
                s->conf.on_foreign(s->conf.arg, vc.dcid[0], p, len, from);
            }
            return;
        }
        if (s->draining) {
            s->conf.on_foreign(s->conf.arg, -1, p, len, from);
            return;
        }
        c = conn_new(s, &hd, &path, now);
        if (c == NULL) {
            return;
        }
    }
    r = ngtcp2_conn_read_pkt(c->q, &path, &pi, p, len, now);
    if (r != 0) {
        conn_close(c, r);
        return;
    }
    mark(c);
}

static void
ng_inject(lab_srv_t *s, const uint8_t *p, size_t len, const void *from)
{
    struct sockaddr_in  sin;

    memcpy(&sin, from, sizeof(sin));
    input(s, p, len, &sin, lab_now());
}

static int
ng_readable(lab_srv_t *s)
{
    int              i, n, b;
    size_t           len, seg, off;
    uint64_t         now;
    struct cmsghdr   *cm;

    for (b = 0; b < s->conf.rx_budget; b++) {
        for (i = 0; i < RX_VEC; i++) {
            s->mm[i].msg_hdr.msg_namelen = sizeof(s->from[i]);
            s->mm[i].msg_hdr.msg_controllen = sizeof(s->ctl[i]);
        }
        n = recvmmsg(s->conf.fd, s->mm, RX_VEC, 0, NULL);
        if (n <= 0) {
            write_all(s);
            return 0;
        }
        s->st.rx_calls++;
        now = lab_now();

        for (i = 0; i < n; i++) {
            len = s->mm[i].msg_len;
            seg = len;
            for (cm = CMSG_FIRSTHDR(&s->mm[i].msg_hdr); cm != NULL;
                 cm = CMSG_NXTHDR(&s->mm[i].msg_hdr, cm))
            {
                if (cm->cmsg_level == SOL_UDP_ && cm->cmsg_type == UDP_GRO) {
                    int  v;
                    memcpy(&v, CMSG_DATA(cm), sizeof(v));
                    seg = v;
                }
            }
            for (off = 0; off < len; off += seg) {
                s->st.rx_dgrams++;
                input(s, s->rx + (size_t) i * RX_BUF + off,
                      len - off < seg ? len - off : seg, &s->from[i], now);
            }
        }
        write_all(s);
        if (n < RX_VEC) {
            /* Probably empty; a new datagram makes a new event. */
            return 0;
        }
    }
    return 1;
}

static void
ng_writable(lab_srv_t *s)
{
    size_t              n = s->tx_len;
    struct sockaddr_in  to = s->tx_to;

    if (n != 0) {
        s->tx_len = 0;
        if (send_tx(s, &to, n, s->tx_gso) != 0) {
            return;
        }
    }
    write_all(s);
}

static int
ng_want_write(lab_srv_t *s)
{
    return s->tx_len != 0;
}

static uint64_t
ng_deadline(lab_srv_t *s)
{
    /* While the socket is full nothing can be written: wait for it. */
    return s->nheap == 0 || s->tx_len != 0 ? LAB_NEVER : s->heap[0]->expiry;
}

static void
ng_timer(lab_srv_t *s)
{
    int       r;
    conn_t    *c;
    uint64_t  now = lab_now(), late;

    while (s->tx_len == 0 && s->nheap != 0 && s->heap[0]->expiry <= now) {
        c = s->heap[0];
        now = lab_now();              /* the library wants it to grow */
        late = now - c->expiry;
        s->st.timers++;
        s->st.late_ns += late;
        if (late > s->st.late_max) {
            s->st.late_max = late;
        }
        if (c->last_call <= now) {
            c->last_call = LAB_NEVER;
            (void) nghttp3_conn_shutdown(c->h3);
        }
        r = ngtcp2_conn_handle_expiry(c->q, now);
        if (r != 0) {
            conn_close(c, r);
            continue;
        }
        if (conn_write(c) == 0 && c->expiry <= now) {
            /* The library wants to send more at once: let others run first. */
            break;
        }
    }
}

static void
ng_respond(lab_srv_t *s, lab_req_t *r, int status)
{
    int                  n;
    char                 code[12];
    conn_t               *c;
    stream_t             *st = r->stream;
    nghttp3_nv           nv[4];
    nghttp3_data_reader  dr = { h3_read_body };

    if (r->dead) {
        free(r);
        return;
    }
    st->req = NULL;
    st->left = r->size;
    c = st->c;
    snprintf(code, sizeof(code), "%d", status % 1000);
    n = snprintf(st->clen, sizeof(st->clen), "%zu", r->size);

#define NV(i, k, v, l, f)                                                     \
    nv[i] = (nghttp3_nv) { (uint8_t *) k, (uint8_t *) v, sizeof(k) - 1, l,     \
                           NGHTTP3_NV_FLAG_NO_COPY_NAME | f }
    NV(0, ":status", code, 3, 0);
    NV(1, "server", "h3lab", 5, NGHTTP3_NV_FLAG_NO_COPY_VALUE);
    NV(2, "content-type", "application/octet-stream", 24,
       NGHTTP3_NV_FLAG_NO_COPY_VALUE);
    NV(3, "content-length", st->clen, n, 0);

    (void) nghttp3_conn_submit_response(c->h3, st->id, nv, 4,
                                        r->size != 0 ? &dr : NULL);
    mark(c);
    free(r);
    (void) s;
}

static int
ng_submit(lab_stream_t *st, const lab_field_t *f, size_t n, int body)
{
    int                  r;
    size_t               i;
    nghttp3_nv           *nv;
    nghttp3_data_reader  dr = { h3_read_body };

    nv = calloc(n, sizeof(*nv));
    if (nv == NULL) {
        return -1;
    }
    for (i = 0; i < n; i++) {
        nv[i].name = (uint8_t *) f[i].name;
        nv[i].namelen = f[i].nlen;
        nv[i].value = (uint8_t *) f[i].value;
        nv[i].valuelen = f[i].vlen;
    }
    r = nghttp3_conn_submit_response(st->c->h3, st->id, nv, n,
                                     body ? &dr : NULL);
    free(nv);
    mark(st->c);
    return r;
}

static void
ng_resume(lab_stream_t *st)
{
    if (st->blocked && st->unacked < UNACKED_MAX) {
        st->blocked = 0;
        (void) nghttp3_conn_resume_stream(st->c->h3, st->id);
        mark(st->c);
    }
}

static void
ng_consume(lab_stream_t *st, size_t n)
{
    consumed(st->c, st->id, n);
    mark(st->c);
}

static void
ng_stop(lab_stream_t *st, int what)
{
    stream_stop(st, what, (what & LAB_STOP_WRITE) ? NGHTTP3_H3_INTERNAL_ERROR
                                                  : NGHTTP3_H3_NO_ERROR);
}

static void
ng_drain(lab_srv_t *s, int close)
{
    conn_t  *c, *next;

    for (c = s->conns; c != NULL; c = next) {
        next = c->next;
        if (close) {
            conn_close(c, 0);
        } else if (c->h3 != NULL && !s->draining) {
            goaway(c);
        }
    }
    s->draining = 1;
    write_all(s);
}

static lab_stats_t *
ng_stats(lab_srv_t *s)
{
    return &s->st;
}

static int
alpn(SSL *ssl, const uint8_t **out, uint8_t *outlen, const uint8_t *in,
    unsigned inlen, void *arg)
{
    unsigned  i;

    (void) ssl; (void) arg;
    for (i = 0; i + in[i] < inlen; i += in[i] + 1) {
        if (in[i] == 2 && memcmp(&in[i + 1], "h3", 2) == 0) {
            *out = &in[i + 1];
            *outlen = 2;
            return SSL_TLSEXT_ERR_OK;
        }
    }
    return SSL_TLSEXT_ERR_ALERT_FATAL;
}

static void
ng_destroy(lab_srv_t *s)
{
    while (s->conns != NULL) {
        conn_close(s->conns, 0);
    }
    SSL_CTX_free(s->ctx);
    free(s->heap);
    free(s->rx);
    free(s->tx);
    free(s);
}

static lab_srv_t *
ng_create(const lab_conf_t *conf)
{
    int        i, on = 1;
    char       *e;
    socklen_t  sl = sizeof(struct sockaddr_in);
    lab_srv_t  *s = calloc(1, sizeof(*s));

    if (s == NULL) {
        return NULL;
    }
    s->conf = *conf;
    if (s->conf.rx_budget <= 0) {
        s->conf.rx_budget = 16;
    }
    s->dtail = &s->dirty;
    s->rx = malloc(RX_VEC * RX_BUF);
    s->tx = malloc(TX_BUF);
    s->cc = NGTCP2_CC_ALGO_CUBIC;
    e = getenv("LAB_CC");
    if (e != NULL && strcmp(e, "reno") == 0) {
        s->cc = NGTCP2_CC_ALGO_RENO;
    } else if (e != NULL && strcmp(e, "bbr") == 0) {
        s->cc = NGTCP2_CC_ALGO_BBR;
    }
    e = getenv("LAB_IDLE_MS");
    s->idle = (e != NULL ? strtoull(e, NULL, 10) : 60000) * NGTCP2_MILLISECONDS;
    rnd(s, s->secret, sizeof(s->secret));
    getsockname(conf->fd, (struct sockaddr *) &s->local, &sl);
    if (conf->gro) {
        setsockopt(conf->fd, SOL_UDP_, UDP_GRO, &on, sizeof(on));
    }
    for (i = 0; i < RX_VEC; i++) {
        s->iov[i].iov_base = s->rx + (size_t) i * RX_BUF;
        s->iov[i].iov_len = RX_BUF;
        s->mm[i].msg_hdr.msg_iov = &s->iov[i];
        s->mm[i].msg_hdr.msg_iovlen = 1;
        s->mm[i].msg_hdr.msg_name = &s->from[i];
        s->mm[i].msg_hdr.msg_control = &s->ctl[i];
    }

#ifndef OPENSSL_IS_AWSLC
    ngtcp2_crypto_ossl_init();
#endif
    s->ctx = SSL_CTX_new(TLS_server_method());
    if (s->ctx == NULL || s->rx == NULL || s->tx == NULL
        || SSL_CTX_use_certificate_chain_file(s->ctx, conf->cert) != 1
        || SSL_CTX_use_PrivateKey_file(s->ctx, conf->key, SSL_FILETYPE_PEM) != 1)
    {
        ERR_print_errors_fp(stderr);
        ng_destroy(s);
        return NULL;
    }
    SSL_CTX_set_min_proto_version(s->ctx, TLS1_3_VERSION);
    SSL_CTX_set_max_proto_version(s->ctx, TLS1_3_VERSION);
    SSL_CTX_set_alpn_select_cb(s->ctx, alpn, NULL);
#ifdef OPENSSL_IS_AWSLC
    ngtcp2_crypto_boringssl_configure_server_context(s->ctx);
#endif
    return s;
}

#ifdef OPENSSL_IS_AWSLC
#define LAB_NAME  "ngtcp2-awslc"
#elif OPENSSL_VERSION_NUMBER >= 0x40000000L
#define LAB_NAME  "ngtcp2-ossl4"
#else
#define LAB_NAME  "ngtcp2-ossl35"
#endif

const lab_backend_t  lab_backend = {
    LAB_NAME, ng_create, ng_readable, ng_writable, ng_want_write, ng_deadline,
    ng_timer, ng_respond, write_all, ng_inject, ng_drain, ng_stats, ng_destroy,
    ng_submit, ng_resume, ng_consume, ng_stop,
};
