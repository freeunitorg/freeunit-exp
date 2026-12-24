/*
 * late PORT CERT KEY: a host that answers after LATE_US (default 3000), and
 * with LATE_DROP=1 the first request of every 1000 never, until the end.
 */
#include "lab.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/timerfd.h>
#include <unistd.h>

static volatile int  stop;
static lab_srv_t     *srv;
static struct { lab_req_t *r; uint64_t at; } q[1 << 16];
static unsigned      head, tail;
static uint64_t      late;
static int           tfd;

static void on_sig(int s) { (void) s; stop = 1; }

static void
arm(void)
{
    struct itimerspec  it = { 0 };

    if (head != tail) {
        it.it_value.tv_sec = q[head].at / 1000000000;
        it.it_value.tv_nsec = q[head].at % 1000000000;
    }
    timerfd_settime(tfd, TFD_TIMER_ABSTIME, &it, NULL);
}

static void
on_request(void *arg, lab_req_t *r)
{
    int  was = head == tail;

    (void) arg;
    memset(r->host, 0xaa, sizeof(r->host));
    q[tail & 0xffff].r = r;
    q[tail++ & 0xffff].at = r->t0 + late;
    if (was) {
        arm();
    }
}

static void
on_time(void *arg)
{
    uint64_t  v;

    (void) arg;
    if (read(tfd, &v, sizeof(v)) < 0) { }
    while (head != tail && q[head & 0xffff].at <= lab_now()) {
        lab_backend.respond(srv, q[head++ & 0xffff].r, 200);
    }
    head &= 0xffff; tail = head + ((tail - head) & 0xffff);
    lab_backend.flush(srv);
    arm();
}

int
main(int argc, char **argv)
{
    char        *e = getenv("LATE_US");
    lab_conf_t  c = { 0 };

    if (argc < 4) {
        return 2;
    }
    late = (e ? strtoull(e, NULL, 10) : 3000) * 1000;
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    lab_util_init();
    tfd = timerfd_create(CLOCK_MONOTONIC, TFD_NONBLOCK);
    c.fd = lab_udp_socket(atoi(argv[1]), 0);
    c.cert = argv[2];
    c.key = argv[3];
    c.gso = c.gro = 1;
    c.rx_budget = 16;
    c.on_request = on_request;
    srv = lab_backend.create(&c);
    if (c.fd == -1 || srv == NULL) {
        return 1;
    }
    lab_loop_run(&lab_backend, srv, c.fd, tfd, on_time, NULL, 0, &stop);
    while (head != tail) {
        lab_backend.respond(srv, q[head++ & 0xffff].r, 200);
    }
    lab_dump_stats(&lab_backend, srv, "exit");
    lab_backend.destroy(srv);
    return 0;
}
