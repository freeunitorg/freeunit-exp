/*
 * A fake backend to test a host without QUIC.  A datagram "GET /<n>" gets n
 * bytes back in datagrams of 1200 bytes (one empty datagram when n is 0).
 * A deadline every 5 ms tests the timers of the host.  Every 64th send acts as
 * if the socket were full, to test want_write() and writable().
 */
#define _GNU_SOURCE
#include "lab.h"
#include <netinet/in.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define PERIOD  5000000u
#define SEG     1200

typedef struct out_s  out_t;

struct out_s {
    lab_req_t           req;
    struct sockaddr_in  peer;
    size_t              left;
    out_t               *next;
};

struct lab_srv_s {
    lab_conf_t   conf;
    lab_stats_t  st;
    uint64_t     next;
    out_t        *head, **tail;
    int          blocked;
};


static lab_srv_t *
fake_create(const lab_conf_t *conf)
{
    lab_srv_t  *s = calloc(1, sizeof(lab_srv_t));

    if (s != NULL) {
        s->conf = *conf;
        s->tail = &s->head;
        s->next = lab_now() + PERIOD;
    }
    return s;
}


static void
fake_flush(lab_srv_t *s)
{
    out_t    *o;
    size_t   n;
    ssize_t  r;

    while (!s->blocked && (o = s->head) != NULL) {
        n = o->left < SEG ? o->left : SEG;

        if (++s->st.tx_calls % 64 == 0) {
            r = -1;
        } else {
            r = sendto(s->conf.fd, lab_body, n, 0,
                       (struct sockaddr *) &o->peer, sizeof(o->peer));
        }
        if (r < 0) {
            s->st.tx_blocked++;
            s->blocked = 1;
            return;
        }
        s->st.tx_dgrams++;
        o->left -= n;

        if (o->left == 0) {
            s->head = o->next;
            if (s->head == NULL) {
                s->tail = &s->head;
            }
            free(o);
        }
    }
}


static int
fake_readable(lab_srv_t *s)
{
    int        i;
    char       buf[2048];
    out_t      *o;
    ssize_t    n;
    socklen_t  len;

    for (i = 0; i < s->conf.rx_budget; i++) {
        o = calloc(1, sizeof(out_t));
        len = sizeof(o->peer);
        n = recvfrom(s->conf.fd, buf, sizeof(buf), 0,
                     (struct sockaddr *) &o->peer, &len);
        if (n < 0) {
            free(o);
            fake_flush(s);
            return 0;
        }
        s->st.rx_calls++;
        s->st.rx_dgrams++;

        if (n < 5 || memcmp(buf, "GET /", 5) != 0) {
            free(o);
            continue;
        }
        s->st.reqs++;
        o->req.size = lab_parse_size((uint8_t *) buf + 4, n - 4);
        o->req.t0 = lab_now();
        o->req.stream = o;
        s->conf.on_request(s->conf.arg, &o->req);
    }
    fake_flush(s);
    return 1;
}


static void
fake_writable(lab_srv_t *s)
{
    s->blocked = 0;
    fake_flush(s);
}


static int
fake_want_write(lab_srv_t *s)
{
    return s->blocked;
}


static uint64_t
fake_deadline(lab_srv_t *s)
{
    return s->next;
}


static void
fake_timer(lab_srv_t *s)
{
    uint64_t  now = lab_now(), late;

    if (now < s->next) {
        return;
    }
    late = now - s->next;
    s->st.timers++;
    s->st.late_ns += late;
    if (late > s->st.late_max) {
        s->st.late_max = late;
    }
    s->next = (late < PERIOD ? s->next : now) + PERIOD;
}


static void
fake_respond(lab_srv_t *s, lab_req_t *req, int status)
{
    out_t  *o = req->stream;

    (void) status;
    o->left = req->size;
    o->next = NULL;
    *s->tail = o;
    s->tail = &o->next;
}


static lab_stats_t *
fake_stats(lab_srv_t *s)
{
    return &s->st;
}


static void
fake_destroy(lab_srv_t *s)
{
    out_t  *o;

    while ((o = s->head) != NULL) {
        s->head = o->next;
        free(o);
    }
    close(s->conf.fd);
    free(s);
}


const lab_backend_t  lab_backend = {
    "fake", fake_create, fake_readable, fake_writable, fake_want_write,
    fake_deadline, fake_timer, fake_respond, fake_flush, NULL, NULL, fake_stats,
    fake_destroy,
};
