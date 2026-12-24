/*
 * HTTP/3 lab.  One interface between a QUIC backend and the loop that runs it.
 *
 * A backend (lab_ngtcp2.c, lab_ossl.c) owns the connections on one UDP socket.
 * A host (lab_main.c standalone, nxt_h3lab.c in the router) owns the loop.
 * A backend instance is used by one thread only; it never blocks and it never
 * polls: the host tells it that the socket is readable or that time has come.
 */

#ifndef LAB_H
#define LAB_H

#include <stddef.h>
#include <stdint.h>
#include <time.h>

#define LAB_NEVER  UINT64_MAX

typedef struct lab_srv_s  lab_srv_t;            /* defined by each backend */

/*
 * A request.  The backend allocates it and calls conf->on_request() when the
 * header section is complete.  The host answers exactly once with
 * be->respond(), from inside on_request() or later, on the backend's thread.
 * If the stream or the connection dies earlier, the backend keeps the
 * lab_req_t (marked dead) until respond() comes, and frees it there.
 */
typedef struct {
    size_t      size;              /* body bytes asked for: GET /<size> */
    uint64_t    t0;                /* lab_now() when the headers were complete */
    void        *stream;           /* backend private */
    int         dead;              /* backend private */
    _Alignas(16) char  host[160];  /* host private: queue links and so on */
} lab_req_t;

typedef struct {
    uint64_t    rx_calls, rx_dgrams;   /* recv syscalls that gave data, datagrams */
    uint64_t    tx_calls, tx_dgrams;   /* send syscalls, datagrams (GSO segments) */
    uint64_t    tx_blocked;            /* EAGAIN on send */
    uint64_t    reqs, conns, conns_now;
    uint64_t    timers;                /* timer() calls that had work */
    uint64_t    late_ns, late_max;     /* sum and maximum of timer lateness */
} lab_stats_t;

/*
 * Real requests.  With conf->app the backend does not make a lab_req_t: it
 * gives the fields and the body to the host, and gets the answer from it.
 * "st" is a stream of the backend and "rq" is what begin() has returned for
 * it.  The host may call submit(), resume(), consume() and stop() from inside
 * of these calls; flush() comes later.
 */
typedef struct lab_stream_s  lab_stream_t;     /* defined by each backend */

typedef struct {
    const uint8_t  *name, *value;
    size_t         nlen, vlen;
} lab_field_t;

typedef struct lab_app_s {
    /* NULL: the request is refused, the client may send it again. */
    void        *(*begin)(lab_stream_t *st, const void *from);
    /* Not 0: the connection ends. */
    int         (*field)(void *rq, const lab_field_t *f);
    void        (*fields_done)(void *rq, int fin);
    /* The client may send as many bytes more as consume() tells. */
    void        (*data)(void *rq, const uint8_t *p, size_t n);
    void        (*end)(void *rq);
    /* Copies the next part of the answer.  0 without eof: wait for resume(). */
    size_t      (*read)(void *rq, uint8_t *buf, size_t size, int *eof);
    /* The stream is over, or the client has given it up.  "st" is no longer
       valid after this call, "rq" belongs to the host. */
    void        (*gone)(void *rq);
} lab_app_t;

#define LAB_STOP_READ   1             /* the rest of the body is not needed */
#define LAB_STOP_WRITE  2             /* the answer cannot be completed */

typedef struct {
    int         fd;                    /* bound, non-blocking UDP socket */
    const char  *cert, *key;           /* PEM files */
    int         gso, gro;              /* use UDP_SEGMENT / UDP_GRO if the backend can */
    int         rx_budget;             /* datagram batches per readable() call */
    void        (*on_request)(void *arg, lab_req_t *req);
    void        *arg;

    /* Several threads with a socket each on one port (SO_REUSEPORT).  With
       workers > 1 the first byte of each connection ID is the worker. */
    int         worker, workers;
    /* A datagram of a connection of another worker, or with worker -1 the
       first one of a new connection that a draining backend does not take; the
       memory is valid only during the call.  from is a struct sockaddr_in. */
    void        (*on_foreign)(void *arg, int worker, const uint8_t *p,
                    size_t len, const void *from);

    const lab_app_t  *app;             /* NULL: answers come from lab_body */
} lab_conf_t;

typedef struct {
    const char  *name;

    lab_srv_t   *(*create)(const lab_conf_t *conf);

    /* The socket is readable.  Returns 1 when the budget ended before EAGAIN:
       the host must call again (after other work), without a new poll event. */
    int         (*readable)(lab_srv_t *srv);

    /* The socket is writable again.  Needed only while want_write() is 1. */
    void        (*writable)(lab_srv_t *srv);
    int         (*want_write)(lab_srv_t *srv);

    /* CLOCK_MONOTONIC ns of the next timer, LAB_NEVER if none.  Ask again
       after every other call. */
    uint64_t    (*deadline)(lab_srv_t *srv);
    void        (*timer)(lab_srv_t *srv);

    /* Body of req->size bytes comes from lab_body.  Only queues the answer;
       flush() sends what respond() queued outside of on_request(). */
    void        (*respond)(lab_srv_t *srv, lab_req_t *req, int status);
    void        (*flush)(lab_srv_t *srv);

    /* A datagram that another worker got; flush() comes after a batch.  NULL
       if the backend has no workers. */
    void        (*inject)(lab_srv_t *srv, const uint8_t *p, size_t len,
                    const void *from);

    /* No new connections from now on.  With close = 0 the clients get GOAWAY
       and each connection ends after its last answer; with 1 all end now. */
    void        (*drain)(lab_srv_t *srv, int close);

    lab_stats_t *(*stats)(lab_srv_t *srv);
    void        (*destroy)(lab_srv_t *srv);

    /* For conf->app; NULL if the backend has no such mode.  submit() copies
       the fields and returns 0 if it can send them. */
    int         (*submit)(lab_stream_t *st, const lab_field_t *f, size_t n,
                    int body);
    void        (*resume)(lab_stream_t *st);
    void        (*consume)(lab_stream_t *st, size_t n);
    void        (*stop)(lab_stream_t *st, int what);
} lab_backend_t;

extern const lab_backend_t  lab_backend;      /* one backend per library */

/* Shared, in lab_util.c. */
#define LAB_BODY_MAX  (64u << 20)
extern uint8_t  *lab_body;                    /* LAB_BODY_MAX bytes, never moves */
int   lab_util_init(void);
int   lab_udp_socket(int port, int reuseport); /* 127.0.0.1, 4 MB buffers, non-blocking */
size_t lab_parse_size(const uint8_t *path, size_t len);  /* "/123" -> 123, capped */
void  lab_dump_stats(const lab_backend_t *be, lab_srv_t *srv, const char *tag);

/*
 * The simple loop: own epoll, ns timers (epoll_pwait2).  ms_timers=1 rounds up
 * to 1 ms like the FreeUnit engine.  extra_fd (or -1) is polled too and
 * on_extra() is called when it is readable.  Runs until *stop is set.
 */
void  lab_loop_run(const lab_backend_t *be, lab_srv_t *srv, int fd,
          int extra_fd, void (*on_extra)(void *arg), void *arg,
          int ms_timers, volatile int *stop);

static inline uint64_t
lab_now(void)
{
    struct timespec  ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t) ts.tv_sec * 1000000000u + ts.tv_nsec;
}

#endif
