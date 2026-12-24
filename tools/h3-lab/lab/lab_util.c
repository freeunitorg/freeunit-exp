#define _GNU_SOURCE
#include "lab.h"
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <unistd.h>

uint8_t  *lab_body;

int
lab_util_init(void)
{
    if (lab_body == NULL) {
        lab_body = mmap(NULL, LAB_BODY_MAX, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (lab_body == MAP_FAILED) {
            lab_body = NULL;
            return -1;
        }
        memset(lab_body, 'x', LAB_BODY_MAX);
    }
    return 0;
}

int
lab_udp_socket(int port, int reuseport)
{
    int                 fd, on = 1, sz = 4 << 20;
    struct sockaddr_in  sin = { .sin_family = AF_INET,
                                .sin_port = htons(port),
                                .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };

    fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd == -1) {
        return -1;
    }
    if (reuseport) {
        setsockopt(fd, SOL_SOCKET, SO_REUSEPORT, &on, sizeof(on));
    }
    setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &sz, sizeof(sz));
    setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &sz, sizeof(sz));
    if (bind(fd, (struct sockaddr *) &sin, sizeof(sin)) != 0) {
        close(fd);
        return -1;
    }
    return fd;
}

size_t
lab_parse_size(const uint8_t *path, size_t len)
{
    size_t  i, n = 0;

    for (i = 1; i < len && path[i] >= '0' && path[i] <= '9'; i++) {
        n = n * 10 + (path[i] - '0');
        if (n > LAB_BODY_MAX) {
            return LAB_BODY_MAX;
        }
    }
    return n;
}

void
lab_dump_stats(const lab_backend_t *be, lab_srv_t *srv, const char *tag)
{
    lab_stats_t    *s = be->stats(srv);
    struct rusage  ru;

    getrusage(RUSAGE_THREAD, &ru);
    fprintf(stderr, "{\"tag\":\"%s\",\"backend\":\"%s\",\"reqs\":%lu,\"conns\":%lu,"
            "\"conns_now\":%lu,\"rx_calls\":%lu,\"rx_dgrams\":%lu,"
            "\"tx_calls\":%lu,\"tx_dgrams\":%lu,\"tx_blocked\":%lu,"
            "\"timers\":%lu,\"late_avg_us\":%.1f,\"late_max_us\":%.1f,"
            "\"utime\":%.3f,\"stime\":%.3f,\"maxrss_kb\":%ld}\n",
            tag, be->name, s->reqs, s->conns, s->conns_now, s->rx_calls,
            s->rx_dgrams, s->tx_calls, s->tx_dgrams, s->tx_blocked, s->timers,
            s->timers ? s->late_ns / 1e3 / s->timers : 0.0, s->late_max / 1e3,
            ru.ru_utime.tv_sec + ru.ru_utime.tv_usec / 1e6,
            ru.ru_stime.tv_sec + ru.ru_stime.tv_usec / 1e6, ru.ru_maxrss);
}

void
lab_loop_run(const lab_backend_t *be, lab_srv_t *srv, int fd, int extra_fd,
    void (*on_extra)(void *arg), void *arg, int ms_timers, volatile int *stop)
{
    int                 ep, i, n, more = 0, out = 0, want;
    uint64_t            now, dl;
    struct timespec     ts, *tp;
    struct epoll_event  ev, evs[4];

    ep = epoll_create1(EPOLL_CLOEXEC);
    ev.events = EPOLLIN;
    ev.data.fd = fd;
    epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
    if (extra_fd != -1) {
        ev.data.fd = extra_fd;
        epoll_ctl(ep, EPOLL_CTL_ADD, extra_fd, &ev);
    }

    while (!*stop) {
        want = be->want_write(srv);
        if (want != out) {
            ev.events = EPOLLIN | (want ? EPOLLOUT : 0);
            ev.data.fd = fd;
            epoll_ctl(ep, EPOLL_CTL_MOD, fd, &ev);
            out = want;
        }

        tp = &ts;
        dl = more ? 0 : be->deadline(srv);
        if (dl == LAB_NEVER) {
            ts = (struct timespec) { 1, 0 };       /* look at *stop */
        } else {
            now = lab_now();
            dl = dl > now ? dl - now : 0;
            if (ms_timers) {
                dl = (dl + 999999) / 1000000 * 1000000;
            }
            if (dl > 1000000000) {
                dl = 1000000000;
            }
            ts.tv_sec = dl / 1000000000;
            ts.tv_nsec = dl % 1000000000;
        }

        n = epoll_pwait2(ep, evs, 4, tp, NULL);

        for (i = 0; i < n; i++) {
            if (evs[i].data.fd == extra_fd) {
                on_extra(arg);
                continue;
            }
            if (evs[i].events & EPOLLOUT) {
                be->writable(srv);
            }
            if (evs[i].events & (EPOLLIN | EPOLLERR)) {
                more = be->readable(srv);
            }
        }
        if (n == 0 && more) {
            more = be->readable(srv);
        }
        if (be->deadline(srv) <= lab_now()) {
            be->timer(srv);
        }
    }
    close(ep);
}
