/*
 * HTTP/3 lab backend: OpenSSL's own QUIC server stack plus nghttp3.
 *
 * Two modes, LAB_OSSL_SPLIT=0|1:
 *
 *   0  "one listener": one SSL_new_listener() for the socket, the design that
 *      the OpenSSL documentation describes.  Every SSL_handle_events() walks
 *      all connections (ssl/quic/quic_port.c, ossl_quic_port_subtick()).
 *   1  "listener per peer" (default): this file reads the socket, routes a
 *      datagram by its peer address and gives each peer a listener of its own
 *      with a custom BIO.  One event then costs O(1) in connections, and the
 *      timers are in a heap.  It is still only public API.
 *
 * Readiness: the API has no ready list.  SSL_poll() must be given every
 * object.  Instead the message callback (SSL_set_msg_callback()) reports each
 * received frame, which names the connection and the stream; the lists of
 * active connections and readable streams come from there.
 *
 * The network BIO is our own BIO_METHOD, because BIO_s_datagram() knows
 * neither UDP_SEGMENT nor UDP_GRO, and because we want to count syscalls.
 *
 * Environment: LAB_OSSL_SPLIT (1), LAB_OSSL_SNDBUF (262144, bytes copied into
 * the send buffer of one stream), LAB_OSSL_RETRY (0, address validation).
 */
#define _GNU_SOURCE
#include "lab.h"

#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

#include <nghttp3/nghttp3.h>
#include <openssl/bio.h>
#include <openssl/err.h>
#include <openssl/quic.h>
#include <openssl/ssl.h>

#ifndef UDP_SEGMENT
#define UDP_SEGMENT  103
#endif
#ifndef UDP_GRO
#define UDP_GRO      104
#endif
#define SOL_UDP_     17

#define RX_VEC       32             /* messages per recvmmsg() */
#define RX_BUF_GRO   65536
#define RX_BUF_PLAIN 2048
#define RX_QUEUE     (RX_VEC * 128)
#define TX_VEC       64             /* the kernel's old UDP_MAX_SEGMENTS */
#define ST_HASH      64
#define ENG_HASH     4096
#define RBUF         65536
#define SMALL        4096           /* gather up to this much for one write */

typedef struct conn_s    conn_t;
typedef struct stream_s  stream_t;
typedef struct eng_s     eng_t;

typedef struct req_s {
    lab_req_t       r;              /* first */
    struct req_s    *prev, *next;
} req_t;

struct stream_s {
    SSL             *ssl;
    conn_t          *c;
    uint64_t        id;
    stream_t        *hnext;
    stream_t        *rnext;         /* readable list */
    stream_t        *bprev, *bnext; /* blocked list */
    req_t           *req;
    size_t          size, off;
    uint8_t         readable, check, blocked, rx_done, tx_done;
};

enum {
    EV_ACCEPT = 1,                  /* a frame of a stream we do not know */
    EV_WRITE = 2,                   /* ACK or MAX_*DATA: retry blocked streams */
    EV_CLOSE = 4,                   /* CONNECTION_CLOSE seen or sent */
};

struct conn_s {
    SSL             *ssl;
    eng_t           *e;
    nghttp3_conn    *h3;
    conn_t          *prev, *next;   /* all connections of the engine */
    conn_t          *aprev, *anext; /* active list */
    stream_t        *hash[ST_HASH];
    stream_t        *readable;
    stream_t        *blocked;
    uint8_t         active, busy, closing, ev;
};

/* A listener with its connections.  Mode 0 has one, mode 1 one per peer. */
struct eng_s {
    lab_srv_t       *srv;
    SSL             *listener;
    conn_t          *conns;
    unsigned        nconns;
    uint64_t        deadline;
    int             heap;           /* index, -1 if not in it */
    int             rxhead, rxtail; /* into srv->q, -1 empty */
    eng_t           *tnext;         /* touched */
    eng_t           *dnext;         /* dirty */
    eng_t           *hnext;
    struct sockaddr_in6  key;
    uint8_t         touched, dirty, need_tx, rx_on, tx_blocked;
};

typedef struct {
    uint8_t         *data;
    uint32_t        len;
    int             msg;            /* index of the peer address */
    int             next;
} dgram_t;

struct lab_srv_s {
    lab_conf_t      conf;
    lab_stats_t     st;
    SSL_CTX         *ctx;
    BIO_METHOD      *meth;
    nghttp3_callbacks  cb;
    nghttp3_settings   set;
    eng_t           *one;           /* mode 0 */
    int             split, gso, gro;
    uint64_t        listener_flags;
    size_t          sndbuf;
    unsigned        ntxblocked;
    uint64_t        sweep_at;       /* mode 0: next look at all connections */

    conn_t          *active;
    eng_t           *dirty;
    req_t           *reqs;

    eng_t           **heap;
    int             nheap, aheap;
    eng_t           *ehash[ENG_HASH];

    /* receive */
    int             drained;        /* the last recv emptied the socket */
    int             qhead, qlen;    /* mode 0: consumed, filled */
    size_t          rxsz;
    uint8_t         *rxmem;
    struct mmsghdr  mh[RX_VEC];
    struct iovec    iov[RX_VEC];
    struct sockaddr_in6  peer[RX_VEC];
    union {
        struct cmsghdr  h;
        char            b[CMSG_SPACE(sizeof(int))];
    } ctl[RX_VEC];
    dgram_t         q[RX_QUEUE];
    uint8_t         rbuf[RBUF];
};

static void conn_free(conn_t *c);
static void srv_flush(lab_srv_t *srv);

/* ------------------------------------------------------------------ */
/* Lists and the timer heap                                            */

static void
heap_put(lab_srv_t *srv, int i, eng_t *e)
{
    srv->heap[i] = e;
    e->heap = i;
}

static void
heap_fix(lab_srv_t *srv, int i)
{
    int    p, k;
    eng_t  *e = srv->heap[i];

    while (i > 0 && srv->heap[p = (i - 1) / 2]->deadline > e->deadline) {
        heap_put(srv, i, srv->heap[p]);
        i = p;
    }
    for (;;) {
        k = 2 * i + 1;
        if (k >= srv->nheap) {
            break;
        }
        if (k + 1 < srv->nheap
            && srv->heap[k + 1]->deadline < srv->heap[k]->deadline)
        {
            k++;
        }
        if (srv->heap[k]->deadline >= e->deadline) {
            break;
        }
        heap_put(srv, i, srv->heap[k]);
        i = k;
    }
    heap_put(srv, i, e);
}

static int
heap_add(lab_srv_t *srv, eng_t *e)
{
    if (srv->nheap == srv->aheap) {
        int    n = srv->aheap ? srv->aheap * 2 : 64;
        eng_t  **h = realloc(srv->heap, n * sizeof(*h));
        if (h == NULL) {
            return -1;
        }
        srv->heap = h;
        srv->aheap = n;
    }
    heap_put(srv, srv->nheap++, e);
    heap_fix(srv, e->heap);
    return 0;
}

static void
heap_del(lab_srv_t *srv, eng_t *e)
{
    int    i = e->heap;
    eng_t  *last = srv->heap[--srv->nheap];

    if (last != e) {
        heap_put(srv, i, last);
        heap_fix(srv, i);
    }
    e->heap = -1;
}

static void
conn_activate(conn_t *c)
{
    lab_srv_t  *srv = c->e->srv;

    if (!c->active) {
        c->active = 1;
        c->aprev = NULL;
        c->anext = srv->active;
        if (srv->active != NULL) {
            srv->active->aprev = c;
        }
        srv->active = c;
    }
}

static void
conn_deactivate(conn_t *c)
{
    if (c->active) {
        c->active = 0;
        if (c->aprev != NULL) {
            c->aprev->anext = c->anext;
        } else {
            c->e->srv->active = c->anext;
        }
        if (c->anext != NULL) {
            c->anext->aprev = c->aprev;
        }
    }
}

static void
eng_dirty(eng_t *e)
{
    if (!e->dirty) {
        e->dirty = 1;
        e->dnext = e->srv->dirty;
        e->srv->dirty = e;
    }
}

static stream_t **
st_slot(conn_t *c, uint64_t id)
{
    stream_t  **p = &c->hash[(id >> 2 ^ id << 4) % ST_HASH];

    while (*p != NULL && (*p)->id != id) {
        p = &(*p)->hnext;
    }
    return p;
}

static void
st_mark(stream_t *s)
{
    if (!s->readable) {
        s->readable = 1;
        s->rnext = s->c->readable;
        s->c->readable = s;
    }
}

static void
st_block(stream_t *s)
{
    conn_t  *c = s->c;

    if (!s->blocked) {
        s->blocked = 1;
        s->bprev = NULL;
        s->bnext = c->blocked;
        if (c->blocked != NULL) {
            c->blocked->bprev = s;
        }
        c->blocked = s;
    }
}

static void
st_unblock(stream_t *s)
{
    if (s->blocked) {
        s->blocked = 0;
        if (s->bprev != NULL) {
            s->bprev->bnext = s->bnext;
        } else {
            s->c->blocked = s->bnext;
        }
        if (s->bnext != NULL) {
            s->bnext->bprev = s->bprev;
        }
    }
}

/* ------------------------------------------------------------------ */
/* Socket                                                              */

/* One recvmmsg() into our buffers; fills srv->q.  Returns datagrams. */
static int
sock_rx(lab_srv_t *srv)
{
    int             i, n, k = 0;
    size_t          off, len, seg;
    struct cmsghdr  *cm;

    srv->qhead = srv->qlen = 0;

    for (i = 0; i < RX_VEC; i++) {
        srv->mh[i].msg_hdr.msg_namelen = sizeof(srv->peer[0]);
        srv->mh[i].msg_hdr.msg_controllen = srv->gro ? sizeof(srv->ctl[0]) : 0;
        srv->mh[i].msg_hdr.msg_flags = 0;
    }

    do {
        n = recvmmsg(srv->conf.fd, srv->mh, RX_VEC, 0, NULL);
    } while (n == -1 && errno == EINTR);

    srv->drained = n < RX_VEC;
    if (n <= 0) {
        return 0;
    }
    srv->st.rx_calls++;

    for (i = 0; i < n; i++) {
        len = seg = srv->mh[i].msg_len;
        if (srv->mh[i].msg_hdr.msg_flags & MSG_TRUNC) {
            continue;
        }
        if (srv->gro) {
            cm = CMSG_FIRSTHDR(&srv->mh[i].msg_hdr);
            if (cm != NULL && cm->cmsg_level == SOL_UDP_
                && cm->cmsg_type == UDP_GRO)
            {
                int  v;
                memcpy(&v, CMSG_DATA(cm), sizeof(v));
                if (v > 0) {
                    seg = v;
                }
            }
        }
        for (off = 0; off < len && k < RX_QUEUE; off += seg) {
            srv->q[k].data = (uint8_t *) srv->iov[i].iov_base + off;
            srv->q[k].len = len - off < seg ? len - off : seg;
            srv->q[k].msg = i;
            srv->q[k].next = -1;
            k++;
        }
    }
    srv->st.rx_dgrams += k;
    srv->qlen = k;
    return k;
}

static void
peer_to_bio(BIO_ADDR *a, const struct sockaddr_in6 *sa)
{
    const struct sockaddr_in  *s4 = (const struct sockaddr_in *) sa;

    if (a == NULL) {
        return;
    }
    if (sa->sin6_family == AF_INET) {
        BIO_ADDR_rawmake(a, AF_INET, &s4->sin_addr, 4, s4->sin_port);
    } else {
        BIO_ADDR_rawmake(a, AF_INET6, &sa->sin6_addr, 16, sa->sin6_port);
    }
}

static socklen_t
bio_to_peer(struct sockaddr_in6 *sa, const BIO_ADDR *a)
{
    size_t              l;
    struct sockaddr_in  *s4 = (struct sockaddr_in *) sa;

    memset(sa, 0, sizeof(*sa));
    if (BIO_ADDR_family(a) == AF_INET) {
        l = 4;
        s4->sin_family = AF_INET;
        s4->sin_port = BIO_ADDR_rawport(a);
        BIO_ADDR_rawaddress(a, &s4->sin_addr, &l);
        return sizeof(*s4);
    }
    l = 16;
    sa->sin6_family = AF_INET6;
    sa->sin6_port = BIO_ADDR_rawport(a);
    BIO_ADDR_rawaddress(a, &sa->sin6_addr, &l);
    return sizeof(*sa);
}

#define MSG_AT(i)  ((BIO_MSG *) ((char *) msg + (i) * stride))

static int
bio_copy_out(dgram_t *d, lab_srv_t *srv, BIO_MSG *m)
{
    if (d->len > m->data_len) {
        return 0;                   /* larger than the buffer: drop */
    }
    memcpy(m->data, d->data, d->len);
    m->data_len = d->len;
    m->flags = 0;
    peer_to_bio(m->peer, &srv->peer[d->msg]);
    return 1;
}

static int
bio_rx(BIO *b, BIO_MSG *msg, size_t stride, size_t num, uint64_t flags,
    size_t *done)
{
    int        i, n;
    size_t     k = 0;
    eng_t      *e = BIO_get_data(b);
    lab_srv_t  *srv = e->srv;

    (void) flags;
    *done = 0;

    if (!e->rx_on) {
        goto again;
    }

    if (srv->split) {
        while (e->rxhead != -1 && k < num) {
            dgram_t  *d = &srv->q[e->rxhead];
            e->rxhead = d->next;
            k += bio_copy_out(d, srv, MSG_AT(k));
        }

    } else if (srv->gro) {
        if (srv->qhead == srv->qlen) {
            sock_rx(srv);
        }
        while (srv->qhead < srv->qlen && k < num) {
            k += bio_copy_out(&srv->q[srv->qhead++], srv, MSG_AT(k));
        }

    } else {
        /* Like BIO_s_datagram(): straight into the buffers of OpenSSL. */
        struct mmsghdr  mh[RX_VEC];
        struct iovec    iov[RX_VEC];

        if (num > RX_VEC) {
            num = RX_VEC;
        }
        memset(mh, 0, num * sizeof(mh[0]));
        for (i = 0; i < (int) num; i++) {
            iov[i].iov_base = MSG_AT(i)->data;
            iov[i].iov_len = MSG_AT(i)->data_len;
            mh[i].msg_hdr.msg_iov = &iov[i];
            mh[i].msg_hdr.msg_iovlen = 1;
            mh[i].msg_hdr.msg_name = &srv->peer[i];
            mh[i].msg_hdr.msg_namelen = sizeof(srv->peer[i]);
        }
        do {
            n = recvmmsg(srv->conf.fd, mh, num, 0, NULL);
        } while (n == -1 && errno == EINTR);

        srv->drained = n < (int) num;
        if (n > 0) {
            srv->st.rx_calls++;
            srv->st.rx_dgrams += n;
            for (i = 0; i < n; i++) {
                MSG_AT(i)->data_len = mh[i].msg_len;
                MSG_AT(i)->flags = 0;
                peer_to_bio(MSG_AT(i)->peer, &srv->peer[i]);
            }
            k = n;
        }
    }

    if (k > 0) {
        *done = k;
        return 1;
    }

again:
    ERR_raise(ERR_LIB_BIO, BIO_R_NON_FATAL);
    return 0;
}

/* Returns datagrams sent (or dropped on a hard error), 0 on EAGAIN. */
static int
sock_tx(lab_srv_t *srv, struct sockaddr_in6 *sa, socklen_t salen,
    struct iovec *iov, int n, size_t seg)
{
    int            i, r;
    struct mmsghdr mh[TX_VEC];
    union {
        struct cmsghdr  h;
        char            b[CMSG_SPACE(sizeof(uint16_t))];
    } ctl;

    if (n > 1 && srv->gso) {
        uint16_t       v = seg;
        struct msghdr  m = { .msg_name = sa, .msg_namelen = salen,
                             .msg_iov = iov, .msg_iovlen = n,
                             .msg_control = &ctl,
                             .msg_controllen = sizeof(ctl) };

        memset(&ctl, 0, sizeof(ctl));
        ctl.h.cmsg_level = SOL_UDP_;
        ctl.h.cmsg_type = UDP_SEGMENT;
        ctl.h.cmsg_len = CMSG_LEN(sizeof(v));
        memcpy(CMSG_DATA(&ctl.h), &v, sizeof(v));

        do {
            r = sendmsg(srv->conf.fd, &m, 0);
        } while (r == -1 && errno == EINTR);
        srv->st.tx_calls++;
        if (r >= 0) {
            srv->st.tx_dgrams += n;
            return n;
        }
        if (errno == EAGAIN || errno == ENOBUFS) {
            return 0;
        }
        if (errno == EIO || errno == EINVAL || errno == EMSGSIZE) {
            srv->gso = 0;           /* no GSO on this path: go on without */
        }
    }

    memset(mh, 0, n * sizeof(mh[0]));
    for (i = 0; i < n; i++) {
        mh[i].msg_hdr.msg_name = sa;
        mh[i].msg_hdr.msg_namelen = salen;
        mh[i].msg_hdr.msg_iov = &iov[i];
        mh[i].msg_hdr.msg_iovlen = 1;
    }
    do {
        r = n == 1 ? (sendmsg(srv->conf.fd, &mh[0].msg_hdr, 0) < 0 ? -1 : 1)
                   : sendmmsg(srv->conf.fd, mh, n, 0);
    } while (r == -1 && errno == EINTR);
    srv->st.tx_calls++;
    if (r > 0) {
        srv->st.tx_dgrams += r;
        return r;
    }
    /*
     * A hard error must not reach OpenSSL: it would fail the port with every
     * connection on it (quic_channel.c ch_tx(), ossl_quic_port_raise_net_error).
     */
    return errno == EAGAIN || errno == ENOBUFS ? 0 : 1;
}

static int
bio_tx(BIO *b, BIO_MSG *msg, size_t stride, size_t num, uint64_t flags,
    size_t *done)
{
    int                  n, r;
    size_t               i = 0, seg, total;
    socklen_t            salen;
    eng_t                *e = BIO_get_data(b);
    lab_srv_t            *srv = e->srv;
    struct iovec         iov[TX_VEC];
    struct sockaddr_in6  sa, next;

    (void) flags;
    *done = 0;
    if (num == 0) {
        return 1;
    }

    salen = bio_to_peer(&sa, MSG_AT(0)->peer);

    while (i < num) {
        /* A run of equal sizes, of which the last may be shorter. */
        seg = total = MSG_AT(i)->data_len;
        iov[0].iov_base = MSG_AT(i)->data;
        iov[0].iov_len = seg;
        for (n = 1; n < TX_VEC && i + n < num; n++) {
            BIO_MSG  *m = MSG_AT(i + n);

            if (m->data_len > seg || iov[n - 1].iov_len != seg
                || total + m->data_len > 65000)
            {
                break;
            }
            bio_to_peer(&next, m->peer);
            if (memcmp(&next, &sa, sizeof(sa)) != 0) {
                break;
            }
            iov[n].iov_base = m->data;
            iov[n].iov_len = m->data_len;
            total += m->data_len;
        }

        r = sock_tx(srv, &sa, salen, iov, n, seg);
        if (r == 0) {
            srv->st.tx_blocked++;
            if (!e->tx_blocked) {
                e->tx_blocked = 1;
                srv->ntxblocked++;
            }
            break;
        }
        i += r;
        if (i < num) {
            salen = bio_to_peer(&sa, MSG_AT(i)->peer);
        }
    }

    *done = i;
    if (i > 0) {
        return 1;
    }
    ERR_raise(ERR_LIB_BIO, BIO_R_NON_FATAL);
    return 0;
}

static long
bio_ctrl(BIO *b, int cmd, long num, void *ptr)
{
    eng_t                *e = BIO_get_data(b);
    BIO_POLL_DESCRIPTOR  *d = ptr;

    (void) num;
    switch (cmd) {
    case BIO_CTRL_FLUSH:
        return 1;
    case BIO_CTRL_DGRAM_GET_CAPS:
    case BIO_CTRL_DGRAM_GET_EFFECTIVE_CAPS:
        return BIO_DGRAM_CAP_HANDLES_DST_ADDR | BIO_DGRAM_CAP_PROVIDES_SRC_ADDR;
    case BIO_CTRL_GET_RPOLL_DESCRIPTOR:
    case BIO_CTRL_GET_WPOLL_DESCRIPTOR:
        d->type = BIO_POLL_DESCRIPTOR_TYPE_SOCK_FD;
        d->value.fd = e->srv->conf.fd;
        return 1;
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* Streams and nghttp3                                                 */

static uint64_t
varint(const uint8_t *p, const uint8_t *end)
{
    int       n;
    uint64_t  v;

    if (p >= end || p + (n = 1 << (*p >> 6)) > end) {
        return UINT64_MAX;
    }
    v = *p++ & 0x3f;
    while (--n > 0) {
        v = v << 8 | *p++;
    }
    return v;
}

/*
 * Called under the lock of the engine: only marks, no SSL call here.
 */
static void
on_msg(int write_p, int version, int ctype, const void *buf, size_t len,
    SSL *ssl, void *arg)
{
    uint64_t       id;
    conn_t         *c = arg;
    stream_t       *s;
    const uint8_t  *p = buf;

    (void) version;
    (void) ssl;

    if (c == NULL || len == 0
        || (ctype != SSL3_RT_QUIC_FRAME_FULL
            && ctype != SSL3_RT_QUIC_FRAME_HEADER))
    {
        return;
    }

    if (write_p && *p != 0x1c && *p != 0x1d) {
        return;
    }

    switch (*p) {
    case 0x02: case 0x03: case 0x10: case 0x11:
        c->ev |= EV_WRITE;
        break;
    case 0x04: case 0x05:
    case 0x08: case 0x09: case 0x0a: case 0x0b:
    case 0x0c: case 0x0d: case 0x0e: case 0x0f:
        id = varint(p + 1, p + len);
        s = *st_slot(c, id);
        if (s == NULL) {
            c->ev |= EV_ACCEPT;
        } else {
            s->check |= *p < 0x08;
            st_mark(s);
        }
        break;
    case 0x1c: case 0x1d:
        c->ev |= EV_CLOSE;
        break;
    }
    conn_activate(c);
}

static void
req_drop(stream_t *s)
{
    if (s->req != NULL) {
        s->req->r.dead = 1;
        s->req->r.stream = NULL;
        s->req = NULL;
    }
}

static void
req_free(lab_srv_t *srv, req_t *rq)
{
    if (rq->prev != NULL) {
        rq->prev->next = rq->next;
    } else {
        srv->reqs = rq->next;
    }
    if (rq->next != NULL) {
        rq->next->prev = rq->prev;
    }
    free(rq);
}

static stream_t *
st_new(conn_t *c, SSL *ssl)
{
    stream_t  *s = calloc(1, sizeof(*s)), **p;

    if (s == NULL) {
        SSL_free(ssl);
        return NULL;
    }
    s->ssl = ssl;
    s->c = c;
    s->id = SSL_get_stream_id(ssl);
    p = st_slot(c, s->id);
    s->hnext = *p;
    *p = s;
    return s;
}

static void
st_free(stream_t *s)
{
    conn_t    *c = s->c;
    stream_t  **p;

    p = st_slot(c, s->id);
    *p = s->hnext;
    st_unblock(s);
    if (s->readable) {
        for (p = &c->readable; *p != s; p = &(*p)->rnext);
        *p = s->rnext;
    }
    req_drop(s);
    /* Data already concluded is still sent and resent after this. */
    SSL_free(s->ssl);
    c->e->need_tx = 1;
    free(s);
}

static void
conn_error(conn_t *c, uint64_t code)
{
    SSL_SHUTDOWN_EX_ARGS  a = { .quic_error_code = code, .quic_reason = "" };

    if (!c->closing) {
        c->closing = 1;
        /* With a stream flush it would do nothing until every byte is acked. */
        SSL_shutdown_ex(c->ssl, SSL_SHUTDOWN_FLAG_RAPID
                        | SSL_SHUTDOWN_FLAG_NO_STREAM_FLUSH
                        | SSL_SHUTDOWN_FLAG_NO_BLOCK, &a, sizeof(a));
        c->e->need_tx = 1;
        ERR_clear_error();
    }
}

static void
st_close(stream_t *s, uint64_t code)
{
    int       r;
    conn_t    *c = s->c;
    uint64_t  id = s->id;

    st_free(s);
    r = nghttp3_conn_close_stream(c->h3, id, code);
    if (r != 0 && r != NGHTTP3_ERR_STREAM_NOT_FOUND) {
        conn_error(c, nghttp3_err_infer_quic_app_error_code(r));
    }
}

static int
cb_begin_headers(nghttp3_conn *h3, int64_t id, void *user, void *su)
{
    (void) su;
    nghttp3_conn_set_stream_user_data(h3, id, *st_slot(user, id));
    return 0;
}

static int
cb_recv_header(nghttp3_conn *h3, int64_t id, int32_t token,
    nghttp3_rcbuf *name, nghttp3_rcbuf *value, uint8_t flags, void *user,
    void *su)
{
    stream_t     *s = su;
    nghttp3_vec  v;

    (void) h3; (void) id; (void) name; (void) flags; (void) user;
    if (s != NULL && token == NGHTTP3_QPACK_TOKEN__PATH) {
        v = nghttp3_rcbuf_get_buf(value);
        s->size = lab_parse_size(v.base, v.len);
    }
    return 0;
}

static int
cb_end_headers(nghttp3_conn *h3, int64_t id, int fin, void *user, void *su)
{
    req_t      *rq;
    stream_t   *s = su;
    lab_srv_t  *srv = ((conn_t *) user)->e->srv;

    (void) h3; (void) id; (void) fin;
    if (s == NULL) {
        return 0;
    }
    rq = calloc(1, sizeof(*rq));
    if (rq == NULL) {
        return NGHTTP3_ERR_CALLBACK_FAILURE;
    }
    rq->r.size = s->size;
    rq->r.t0 = lab_now();
    rq->r.stream = s;
    rq->next = srv->reqs;
    if (srv->reqs != NULL) {
        srv->reqs->prev = rq;
    }
    srv->reqs = rq;
    s->req = rq;
    srv->st.reqs++;
    srv->conf.on_request(srv->conf.arg, &rq->r);
    return 0;
}

static nghttp3_ssize
cb_read_body(nghttp3_conn *h3, int64_t id, nghttp3_vec *vec, size_t cnt,
    uint32_t *flags, void *user, void *su)
{
    stream_t  *s = su;

    (void) h3; (void) id; (void) cnt; (void) user;
    *flags |= NGHTTP3_DATA_FLAG_EOF;
    vec[0].base = lab_body;
    vec[0].len = s->size;
    return 1;
}

static void
be_respond(lab_srv_t *srv, lab_req_t *r, int status)
{
    int                  n;
    char                 st[8], cl[24];
    req_t                *rq = (req_t *) r;
    stream_t             *s = r->stream;
    conn_t               *c;
    nghttp3_data_reader  dr = { .read_data = cb_read_body };

    if (r->dead) {
        req_free(srv, rq);
        return;
    }

    c = s->c;
    s->req = NULL;
    s->size = r->size > LAB_BODY_MAX ? LAB_BODY_MAX : r->size;
    req_free(srv, rq);

    n = snprintf(st, sizeof(st), "%03d", status % 1000);

#define NV(n_, v_, l_, f_)                                                    \
    { .name = (uint8_t *) n_, .namelen = sizeof(n_) - 1,                      \
      .value = (uint8_t *) v_, .valuelen = l_,                                \
      .flags = NGHTTP3_NV_FLAG_NO_COPY_NAME | f_ }

    nghttp3_nv  nv[] = {
        NV(":status", st, n, 0),
        NV("server", "lab-ossl", 8, NGHTTP3_NV_FLAG_NO_COPY_VALUE),
        NV("content-type", "text/plain", 10, NGHTTP3_NV_FLAG_NO_COPY_VALUE),
        NV("content-length", cl, 0, 0),
    };
    nv[3].valuelen = snprintf(cl, sizeof(cl), "%zu", s->size);

    if (nghttp3_conn_submit_response(c->h3, s->id, nv, 4,
                                     s->size ? &dr : NULL) != 0)
    {
        SSL_stream_conclude(s->ssl, 0);
        s->tx_done = 1;
    }
    if (!c->busy) {
        conn_activate(c);
    }
}

/* ------------------------------------------------------------------ */
/* Connections                                                         */

static int
conn_h3(conn_t *c)
{
    int        i;
    SSL        *ssl;
    stream_t   *s[3];
    lab_srv_t  *srv = c->e->srv;

    if (nghttp3_conn_server_new(&c->h3, &srv->cb, &srv->set,
                                nghttp3_mem_default(), c) != 0)
    {
        c->h3 = NULL;
        return -1;
    }
    nghttp3_conn_set_max_client_streams_bidi(c->h3, 100);
    for (i = 0; i < 3; i++) {
        ssl = SSL_new_stream(c->ssl, SSL_STREAM_FLAG_UNI
                                     | SSL_STREAM_FLAG_NO_BLOCK);
        if (ssl == NULL || (s[i] = st_new(c, ssl)) == NULL) {
            return -1;
        }
        s[i]->rx_done = 1;
    }
    if (nghttp3_conn_bind_control_stream(c->h3, s[0]->id) != 0
        || nghttp3_conn_bind_qpack_streams(c->h3, s[1]->id, s[2]->id) != 0)
    {
        return -1;
    }
    return 0;
}

static void
st_read(stream_t *s)
{
    int            e;
    size_t         n;
    conn_t         *c = s->c;
    lab_srv_t      *srv = c->e->srv;
    nghttp3_ssize  r;

    if (s->check) {
        s->check = 0;
        if (SSL_get_stream_write_state(s->ssl) == SSL_STREAM_STATE_RESET_REMOTE
            && !s->tx_done)
        {
            st_close(s, NGHTTP3_H3_REQUEST_CANCELLED);
            return;
        }
    }

    while (!s->rx_done && !c->closing) {
        if (SSL_read_ex(s->ssl, srv->rbuf, sizeof(srv->rbuf), &n)) {
            c->e->need_tx = 1;      /* flow control credit */
            r = nghttp3_conn_read_stream2(c->h3, s->id, srv->rbuf, n, 0,
                                          lab_now());
            if (r < 0) {
                conn_error(c, nghttp3_err_infer_quic_app_error_code(r));
            }
            continue;
        }

        e = SSL_get_error(s->ssl, 0);
        if (e == SSL_ERROR_WANT_READ) {
            return;
        }
        if (e != SSL_ERROR_ZERO_RETURN) {
            ERR_clear_error();
            st_close(s, NGHTTP3_H3_REQUEST_CANCELLED);
            return;
        }
        s->rx_done = 1;
        r = nghttp3_conn_read_stream2(c->h3, s->id, NULL, 0, 1, lab_now());
        if (r < 0) {
            conn_error(c, nghttp3_err_infer_quic_app_error_code(r));
        }
    }

    if (s->rx_done && s->tx_done && !c->closing) {
        st_close(s, NGHTTP3_H3_NO_ERROR);
    }
}

/* Blocked streams that can take data again: O(blocked streams). */
static void
conn_unblock(conn_t *c)
{
    size_t                  i, n = 0, cnt;
    uint64_t                used;
    stream_t                *s, *next, *cand[64];
    SSL_POLL_ITEM           it[64];
    lab_srv_t               *srv = c->e->srv;
    static const struct timeval  zero;

    for (s = c->blocked; ; s = next) {
        if (n == 64 || (s == NULL && n > 0)) {
            SSL_poll(it, n, sizeof(it[0]), &zero,
                     SSL_POLL_FLAG_NO_HANDLE_EVENTS, &cnt);
            for (i = 0; i < n; i++) {
                if (it[i].revents != 0) {
                    st_unblock(cand[i]);
                    nghttp3_conn_unblock_stream(c->h3, cand[i]->id);
                }
            }
            n = 0;
        }
        if (s == NULL) {
            return;
        }
        next = s->bnext;
        if (SSL_get_stream_write_buf_used(s->ssl, &used)
            && used > srv->sndbuf / 2)
        {
            continue;
        }
        cand[n] = s;
        it[n].desc = SSL_as_poll_descriptor(s->ssl);
        it[n].events = SSL_POLL_EVENT_W | SSL_POLL_EVENT_EW;
        it[n].revents = 0;
        n++;
    }
}

/*
 * SSL_write_ex2() always copies into the stream's send buffer (a ring that
 * grows to 6 MB, quic_impl.c MAX_WRITE_BUF_SIZE), so limit what we put there.
 */
static void
conn_write(conn_t *c)
{
    int            fin, err;
    size_t         i, k, take, total, done, n, room;
    int64_t        id;
    uint64_t       used;
    uint8_t        small[SMALL];
    stream_t       *s;
    lab_srv_t      *srv = c->e->srv;
    nghttp3_vec    vec[16];
    nghttp3_ssize  cnt;

    while (!c->closing) {
        id = -1;
        fin = 0;
        cnt = nghttp3_conn_writev_stream(c->h3, &id, &fin, vec, 16);
        if (cnt < 0) {
            conn_error(c, nghttp3_err_infer_quic_app_error_code(cnt));
            return;
        }
        if (id == -1) {
            return;
        }
        s = *st_slot(c, id);
        if (s == NULL) {
            nghttp3_conn_shutdown_stream_write(c->h3, id);
            continue;
        }

        for (total = 0, i = 0; i < (size_t) cnt; i++) {
            total += vec[i].len;
        }
        c->e->need_tx = 1;

        if (total == 0) {
            /*
             * Not SSL_write_ex2(len 0, CONCLUDE): that sets the FIN without
             * putting the stream on the active list (quic_post_write()).
             */
            err = !SSL_stream_conclude(s->ssl, 0);
            nghttp3_conn_add_write_offset(c->h3, id, 0);
            goto wrote;
        }

        room = srv->sndbuf;
        if (total >= SMALL) {
            used = 0;
            SSL_get_stream_write_buf_used(s->ssl, &used);
            room = used < room ? room - used : 0;
        }

        done = 0;
        err = 0;
        i = 0;
        k = 0;                      /* position in vec[i] */

        while (done < total && room > 0) {
            const uint8_t  *p;

            if (vec[i].len - k < SMALL && i + 1 < (size_t) cnt) {
                /* Frame headers: gather them with what follows. */
                for (take = 0; take < SMALL && i < (size_t) cnt; ) {
                    n = vec[i].len - k;
                    n = n < SMALL - take ? n : SMALL - take;
                    memcpy(small + take, vec[i].base + k, n);
                    take += n;
                    k += n;
                    if (k == vec[i].len) {
                        i++;
                        k = 0;
                    }
                }
                p = small;
            } else {
                p = vec[i].base + k;
                take = vec[i].len - k;
                k = 0;
                i++;
            }
            if (take > room) {
                take = room;
            }
            n = 0;
            if (!SSL_write_ex2(s->ssl, p, take,
                               fin && done + take == total
                               ? SSL_WRITE_FLAG_CONCLUDE : 0, &n))
            {
                n = 0;
                err = SSL_get_error(s->ssl, 0) != SSL_ERROR_WANT_WRITE;
            }
            done += n;
            room -= n;
            if (n < take) {
                break;              /* the peer's flow control window */
            }
        }

        if (done > 0) {
            nghttp3_conn_add_write_offset(c->h3, id, done);
            /* OpenSSL has a copy: nghttp3 can drop its buffers now. */
            nghttp3_conn_add_ack_offset(c->h3, id, done);
        }
        if (done < total && !err) {
            nghttp3_conn_block_stream(c->h3, id);
            st_block(s);
            continue;
        }

wrote:
        if (err) {
            ERR_clear_error();
            st_close(s, NGHTTP3_H3_REQUEST_CANCELLED);
        } else if (fin) {
            s->tx_done = 1;
            if (s->rx_done) {
                st_close(s, NGHTTP3_H3_NO_ERROR);
            }
        }
    }
}

/* Returns 1 when the connection has been freed. */
static int
conn_check_close(conn_t *c)
{
    size_t                cnt;
    SSL_POLL_ITEM         it;
    SSL_CONN_CLOSE_INFO   info = { 0 };
    static const struct timeval  zero;

    it.desc = SSL_as_poll_descriptor(c->ssl);
    it.events = SSL_POLL_EVENT_EC | SSL_POLL_EVENT_ECD;
    it.revents = 0;
    SSL_poll(&it, 1, sizeof(it), &zero, SSL_POLL_FLAG_NO_HANDLE_EVENTS, &cnt);

    if (it.revents == 0) {
        return 0;
    }
    if (!(it.revents & SSL_POLL_EVENT_ECD)) {
        SSL_get_conn_close_info(c->ssl, &info, sizeof(info));
        if (info.flags & SSL_CONN_CLOSE_FLAG_LOCAL) {
            c->closing = 1;         /* stay to answer late packets, until ECD */
            return 0;
        }
    }
    conn_free(c);
    return 1;
}

static void
conn_run(conn_t *c)
{
    int       ev = c->ev;
    SSL       *ssl;
    stream_t  *s;

    c->ev = 0;
    eng_dirty(c->e);

    if (ev & EV_CLOSE) {
        if (conn_check_close(c)) {
            return;
        }
    }
    if (c->closing) {
        return;
    }

    c->busy = 1;
    if (c->h3 == NULL) {
        if (!SSL_is_init_finished(c->ssl)) {
            goto out;
        }
        ev |= EV_ACCEPT;
        if (conn_h3(c) != 0) {
            conn_error(c, NGHTTP3_H3_INTERNAL_ERROR);
            goto out;
        }
    }

    if (ev & EV_ACCEPT) {
        while ((ssl = SSL_accept_stream(c->ssl, SSL_ACCEPT_STREAM_NO_BLOCK))
               != NULL)
        {
            s = st_new(c, ssl);
            if (s != NULL) {
                s->tx_done = (s->id & 2) != 0;
                st_mark(s);
            }
        }
    }

    /* The list is newest first; turn it to serve in order of arrival. */
    {
        stream_t  *rev = NULL, *next;

        for (s = c->readable; s != NULL; s = next) {
            next = s->rnext;
            s->rnext = rev;
            rev = s;
        }
        c->readable = rev;
    }
    while (!c->closing && (s = c->readable) != NULL) {
        c->readable = s->rnext;
        s->readable = 0;
        st_read(s);
    }

    if (!c->closing) {
        if ((ev & EV_WRITE) && c->blocked != NULL) {
            conn_unblock(c);
        }
        conn_write(c);
    }

out:
    c->busy = 0;
}

static void
conn_free(conn_t *c)
{
    int       i;
    eng_t     *e = c->e;
    stream_t  *s;

    conn_deactivate(c);
    SSL_set_msg_callback_arg(c->ssl, NULL);
    for (i = 0; i < ST_HASH; i++) {
        while ((s = c->hash[i]) != NULL) {
            st_free(s);
        }
    }
    if (c->h3 != NULL) {
        nghttp3_conn_del(c->h3);
    }
    SSL_free(c->ssl);
    ERR_clear_error();

    if (c->prev != NULL) {
        c->prev->next = c->next;
    } else {
        e->conns = c->next;
    }
    if (c->next != NULL) {
        c->next->prev = c->prev;
    }
    e->nconns--;
    e->srv->st.conns_now--;
    eng_dirty(e);
    free(c);
}

/* ------------------------------------------------------------------ */
/* Engines                                                             */

static eng_t *
eng_new(lab_srv_t *srv)
{
    BIO    *b;
    eng_t  *e = calloc(1, sizeof(*e));

    if (e == NULL) {
        return NULL;
    }
    e->srv = srv;
    e->heap = -1;
    e->rxhead = -1;
    e->deadline = LAB_NEVER;

    e->listener = SSL_new_listener(srv->ctx, srv->listener_flags);
    if (e->listener == NULL) {
        free(e);
        return NULL;
    }
    b = BIO_new(srv->meth);
    if (b == NULL) {
        goto fail;
    }
    BIO_set_data(b, e);
    BIO_set_init(b, 1);
    SSL_set_bio(e->listener, b, b);

    if (!SSL_set_blocking_mode(e->listener, 0)
        || !SSL_listen(e->listener)
        || heap_add(srv, e) != 0)
    {
        goto fail;
    }
    return e;

fail:
    SSL_free(e->listener);
    free(e);
    return NULL;
}

static unsigned
peer_hash(const struct sockaddr_in6 *sa)
{
    uint32_t  h = sa->sin6_port, w[4];

    if (sa->sin6_family == AF_INET) {
        h ^= ((const struct sockaddr_in *) sa)->sin_addr.s_addr;
    } else {
        memcpy(w, &sa->sin6_addr, 16);
        h ^= w[0] ^ w[1] ^ w[2] ^ w[3];
    }
    return (h * 2654435761u) >> 20;      /* 12 bits: ENG_HASH */
}

static void
eng_free(eng_t *e)
{
    eng_t      **p;
    lab_srv_t  *srv = e->srv;

    if (srv->split) {
        for (p = &srv->ehash[peer_hash(&e->key)]; *p != e; p = &(*p)->hnext);
        *p = e->hnext;
    }
    if (e->tx_blocked) {
        srv->ntxblocked--;
    }
    heap_del(srv, e);
    SSL_free(e->listener);
    free(e);
}

/* The engine of a peer.  The key is exact, since recvmmsg() fills it. */
static eng_t *
eng_lookup(lab_srv_t *srv, dgram_t *d)
{
    eng_t                *e, **p;
    struct sockaddr_in6  k;
    struct sockaddr_in6  *sa = &srv->peer[d->msg];

    memset(&k, 0, sizeof(k));
    if (sa->sin6_family == AF_INET) {
        struct sockaddr_in  *a = (struct sockaddr_in *) &k;
        a->sin_family = AF_INET;
        a->sin_port = ((struct sockaddr_in *) sa)->sin_port;
        a->sin_addr = ((struct sockaddr_in *) sa)->sin_addr;
    } else {
        k.sin6_family = AF_INET6;
        k.sin6_port = sa->sin6_port;
        k.sin6_addr = sa->sin6_addr;
    }

    p = &srv->ehash[peer_hash(&k)];
    for (e = *p; e != NULL; e = e->hnext) {
        if (memcmp(&e->key, &k, sizeof(k)) == 0) {
            return e;
        }
    }
    /* Only a long header of a full datagram can start a connection. */
    if (d->len < 1200 || !(d->data[0] & 0x80)) {
        return NULL;
    }
    e = eng_new(srv);
    if (e != NULL) {
        e->key = k;
        e->hnext = *p;
        *p = e;
    }
    return e;
}

/* Run the state machine: receive when rx is set, timers, send. */
static void
eng_tick(eng_t *e, int rx)
{
    int             inf = 1;
    struct timeval  tv;

    if (e->tx_blocked) {
        e->tx_blocked = 0;
        e->srv->ntxblocked--;
    }
    e->rx_on = rx;
    e->need_tx = 0;
    SSL_handle_events(e->listener);

    e->deadline = LAB_NEVER;
    if (SSL_get_event_timeout(e->listener, &tv, &inf) && !inf) {
        /* 1 us up: the timeval is rounded down, and early is a wasted tick. */
        e->deadline = lab_now() + (uint64_t) tv.tv_sec * 1000000000u
                      + tv.tv_usec * 1000u + 1000u;
    }
    heap_fix(e->srv, e->heap);
}

static void
eng_accept(eng_t *e)
{
    SSL        *ssl;
    conn_t     *c;
    lab_srv_t  *srv = e->srv;

    /* Ask first: SSL_accept_connection() on an empty queue runs a full tick. */
    while (SSL_get_accept_connection_queue_len(e->listener) > 0) {
        ssl = SSL_accept_connection(e->listener, SSL_ACCEPT_CONNECTION_NO_BLOCK);
        if (ssl == NULL) {
            break;
        }
        c = calloc(1, sizeof(*c));
        if (c == NULL) {
            SSL_free(ssl);
            break;
        }
        c->ssl = ssl;
        c->e = e;
        /*
         * Explicit event handling: else each SSL_read, SSL_write and
         * SSL_stream_conclude would run the state machine of every connection
         * of the listener.  It cannot be set on the listener itself
         * (quic_impl.c, expect_quic_for_value()).
         */
        if (!SSL_set_event_handling_mode(ssl,
                                    SSL_VALUE_EVENT_HANDLING_MODE_EXPLICIT))
        {
            SSL_free(ssl);
            free(c);
            break;
        }
        SSL_set_default_stream_mode(ssl, SSL_DEFAULT_STREAM_MODE_NONE);
        SSL_set_incoming_stream_policy(ssl, SSL_INCOMING_STREAM_POLICY_ACCEPT,
                                       0);
        SSL_set_mode(ssl, SSL_MODE_ENABLE_PARTIAL_WRITE
                          | SSL_MODE_ACCEPT_MOVING_WRITE_BUFFER);
        SSL_set_msg_callback(ssl, on_msg);
        SSL_set_msg_callback_arg(ssl, c);

        c->next = e->conns;
        if (c->next != NULL) {
            c->next->prev = c;
        }
        e->conns = c;
        e->nconns++;
        srv->st.conns++;
        srv->st.conns_now++;
        c->ev = EV_ACCEPT | EV_CLOSE;
        conn_activate(c);
    }
}

/* Work of the active connections, then send what they wrote. */
static void
srv_flush(lab_srv_t *srv)
{
    eng_t   *e;
    conn_t  *c;

    while (srv->active != NULL || srv->dirty != NULL) {
        while ((c = srv->active) != NULL) {
            conn_deactivate(c);
            conn_run(c);
        }
        while ((e = srv->dirty) != NULL) {
            srv->dirty = e->dnext;
            e->dirty = 0;
            if (srv->split && e->nconns == 0) {
                eng_free(e);
            } else if (e->need_tx) {
                eng_tick(e, 0);
            }
        }
    }
}

/* ------------------------------------------------------------------ */
/* Interface                                                           */

static int
be_readable(lab_srv_t *srv)
{
    int    i, k, n;
    eng_t  *e, *touched, **tail;

    for (i = 0; i < srv->conf.rx_budget; i++) {
        if (!srv->split) {
            srv->drained = 1;
            eng_tick(srv->one, 1);
            eng_accept(srv->one);
            srv_flush(srv);
            if (srv->drained && srv->qhead == srv->qlen) {
                return 0;
            }
            continue;
        }

        n = sock_rx(srv);
        touched = NULL;
        tail = &touched;
        for (k = 0; k < n; k++) {
            e = eng_lookup(srv, &srv->q[k]);
            if (e == NULL) {
                continue;
            }
            if (e->rxhead == -1) {
                e->rxhead = k;
            } else {
                srv->q[e->rxtail].next = k;
            }
            e->rxtail = k;
            if (!e->touched) {
                e->touched = 1;
                e->tnext = NULL;
                *tail = e;
                tail = &e->tnext;
            }
        }
        while ((e = touched) != NULL) {
            touched = e->tnext;
            e->touched = 0;
            while (e->rxhead != -1) {
                eng_tick(e, 1);
            }
            eng_accept(e);
            if (e->nconns == 0) {
                eng_dirty(e);       /* junk: frees the engine */
            }
            srv_flush(srv);
        }
        if (srv->drained) {
            return 0;
        }
    }
    return 1;
}

static uint64_t
be_deadline(lab_srv_t *srv)
{
    uint64_t  d = srv->nheap ? srv->heap[0]->deadline : LAB_NEVER;

    return srv->sweep_at != 0 && srv->sweep_at < d ? srv->sweep_at : d;
}

static void
be_timer(lab_srv_t *srv)
{
    int       n;
    eng_t     *e;
    conn_t    *c, *next;
    uint64_t  now = lab_now(), late = be_deadline(srv);

    if (late > now) {
        return;
    }
    late = now - late;
    srv->st.timers++;
    srv->st.late_ns += late;
    if (late > srv->st.late_max) {
        srv->st.late_max = late;
    }

    for (n = srv->nheap; n > 0 && srv->nheap > 0; n--) {
        e = srv->heap[0];
        if (e->deadline > now) {
            break;
        }
        eng_tick(e, 0);
        eng_dirty(e);
        /* An idle timeout has no frame and so no callback: look. */
        if (srv->split) {
            for (c = e->conns; c != NULL; c = next) {
                next = c->next;
                conn_check_close(c);
            }
        } else if (srv->sweep_at == 0) {
            srv->sweep_at = now + 1000000000u;
        }
        srv_flush(srv);
    }

    if (srv->sweep_at != 0 && srv->sweep_at <= now) {
        srv->sweep_at = 0;
        for (c = srv->one->conns; c != NULL; c = next) {
            next = c->next;
            conn_check_close(c);
        }
        srv_flush(srv);
    }
    ERR_clear_error();
}

static int
be_want_write(lab_srv_t *srv)
{
    return srv->ntxblocked != 0;
}

static void
be_writable(lab_srv_t *srv)
{
    int  i;

    for (i = 0; i < srv->nheap; i++) {
        if (srv->heap[i]->tx_blocked) {
            srv->heap[i]->need_tx = 1;
            eng_dirty(srv->heap[i]);
        }
    }
    srv_flush(srv);
}

static lab_stats_t *
be_stats(lab_srv_t *srv)
{
    return &srv->st;
}

static int
alpn_cb(SSL *ssl, const unsigned char **out, unsigned char *outlen,
    const unsigned char *in, unsigned int inlen, void *arg)
{
    static const unsigned char  h3[] = { 2, 'h', '3' };

    (void) ssl; (void) arg;
    return SSL_select_next_proto((unsigned char **) out, outlen, h3,
                                 sizeof(h3), in, inlen)
           == OPENSSL_NPN_NEGOTIATED ? SSL_TLSEXT_ERR_OK
                                     : SSL_TLSEXT_ERR_ALERT_FATAL;
}

static void
be_destroy(lab_srv_t *srv)
{
    eng_t   *e;
    conn_t  *c;

    if (srv == NULL) {
        return;
    }
    while (srv->nheap > 0) {
        e = srv->heap[0];
        for (c = e->conns; c != NULL; c = c->next) {
            conn_error(c, NGHTTP3_H3_NO_ERROR);
        }
        eng_tick(e, 0);
        while (e->conns != NULL) {
            conn_free(e->conns);
        }
        eng_free(e);
    }
    while (srv->reqs != NULL) {
        req_free(srv, srv->reqs);
    }
    SSL_CTX_free(srv->ctx);
    BIO_meth_free(srv->meth);
    free(srv->heap);
    free(srv->rxmem);
    free(srv);
}

static int
envi(const char *n, int d)
{
    char  *e = getenv(n);

    return e != NULL ? atoi(e) : d;
}

static lab_srv_t *
be_create(const lab_conf_t *conf)
{
    int        i, on = 1;
    lab_srv_t  *srv = calloc(1, sizeof(*srv));

    if (srv == NULL) {
        return NULL;
    }
    srv->conf = *conf;
    if (srv->conf.rx_budget < 1) {
        srv->conf.rx_budget = 1;
    }
    srv->split = envi("LAB_OSSL_SPLIT", 1);
    srv->sndbuf = envi("LAB_OSSL_SNDBUF", 262144);
    if (srv->sndbuf < 2 * SMALL) {
        srv->sndbuf = 2 * SMALL;
    }
    srv->gso = conf->gso;
    srv->gro = conf->gro && setsockopt(conf->fd, SOL_UDP_, UDP_GRO, &on,
                                       sizeof(on)) == 0;
    srv->listener_flags = envi("LAB_OSSL_RETRY", 0)
                          ? 0 : SSL_LISTENER_FLAG_NO_VALIDATE;

    srv->rxsz = srv->gro ? RX_BUF_GRO : RX_BUF_PLAIN;
    srv->rxmem = malloc(srv->rxsz * RX_VEC);
    srv->ctx = SSL_CTX_new(OSSL_QUIC_server_method());
    srv->meth = BIO_meth_new(BIO_get_new_index() | BIO_TYPE_SOURCE_SINK,
                             "lab udp");
    if (srv->rxmem == NULL || srv->ctx == NULL || srv->meth == NULL
        || SSL_CTX_use_certificate_chain_file(srv->ctx, conf->cert) != 1
        || SSL_CTX_use_PrivateKey_file(srv->ctx, conf->key, SSL_FILETYPE_PEM)
           != 1)
    {
        goto fail;
    }
    for (i = 0; i < RX_VEC; i++) {
        srv->iov[i].iov_base = srv->rxmem + i * srv->rxsz;
        srv->iov[i].iov_len = srv->rxsz;
        srv->mh[i].msg_hdr.msg_iov = &srv->iov[i];
        srv->mh[i].msg_hdr.msg_iovlen = 1;
        srv->mh[i].msg_hdr.msg_name = &srv->peer[i];
        srv->mh[i].msg_hdr.msg_control = srv->gro ? &srv->ctl[i] : NULL;
    }
    SSL_CTX_set_alpn_select_cb(srv->ctx, alpn_cb, NULL);

    BIO_meth_set_sendmmsg(srv->meth, bio_tx);
    BIO_meth_set_recvmmsg(srv->meth, bio_rx);
    BIO_meth_set_ctrl(srv->meth, bio_ctrl);

    srv->cb.begin_headers = cb_begin_headers;
    srv->cb.recv_header = cb_recv_header;
    srv->cb.end_headers = cb_end_headers;
    nghttp3_settings_default(&srv->set);
    srv->set.qpack_max_dtable_capacity = 4096;
    srv->set.qpack_blocked_streams = 100;

    if (!srv->split && (srv->one = eng_new(srv)) == NULL) {
        goto fail;
    }
    return srv;

fail:
    ERR_print_errors_fp(stderr);
    be_destroy(srv);
    return NULL;
}

const lab_backend_t  lab_backend = {
#if OPENSSL_VERSION_NUMBER >= 0x40000000L
    .name = "ossl41",
#else
    .name = "ossl35",
#endif
    .create = be_create,
    .readable = be_readable,
    .writable = be_writable,
    .want_write = be_want_write,
    .deadline = be_deadline,
    .timer = be_timer,
    .respond = be_respond,
    .flush = srv_flush,
    .stats = be_stats,
    .destroy = be_destroy,
};
