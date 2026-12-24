/*
 * udprelay: a UDP relay on 127.0.0.1 that imitates a link.
 *
 *   udprelay LISTEN_PORT TARGET_PORT [options]
 *     --delay-ms D    one-way delay, each direction (default 0)
 *     --loss P        random loss in percent, each direction (default 0)
 *     --rate-mbit R   link rate, each direction (default 0: no limit)
 *     --burst-kb B    bytes that may pass at line speed after silence
 *                     (token bucket depth; default 0: one packet)
 *     --queue-kb Q    drop-tail queue before the rate limit (default 256)
 *     --mtu M         largest UDP payload; larger ones are dropped (1472)
 *     --seed S        loss is a function of (seed, direction, packet index)
 *     --rebind-ms N   every N ms each client gets a new upstream socket
 *     --spin-us U     spin for the last U us before a deadline (default 200)
 *     --busy          never sleep
 *     --fifo          SCHED_FIFO priority 1; do not mix it with --busy on a
 *                     core that others need
 *
 * Model, per direction, one link shared by all clients:
 *   arrival -> loss -> size check -> drop-tail queue + token bucket -> delay.
 * The arrival time is the kernel receive timestamp, so a late wakeup of the
 * relay does not add to the delay.  Rate and queue count the UDP payload + 28.
 * UDP_GRO is never set, so the kernel splits what a peer sent with GSO; every
 * datagram leaves alone (sendmmsg, no UDP_SEGMENT).  ECN marks are not kept.
 *
 * Counters: one JSON line on stdout on SIGTERM/SIGINT, and on SIGUSR1.
 * "late" is real send time minus due time.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <getopt.h>
#include <netinet/in.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define BATCH      64
#define SLOT       2048
#define NSLOTS     (1u << 18)           /* 512 MB of address space, used LIFO */
#define NCLI       65536
#define HASH       (1u << 17)
#define KEEP       4                    /* sockets per client: new one + old */
#define NEVER      UINT64_MAX
#define OVERHEAD   28

typedef struct {
    struct sockaddr_in  addr;
    int                 fd[KEEP];       /* fd[cur] is the active one */
    uint32_t            ovfl[KEEP];     /* SO_RXQ_OVFL seen */
    int                 cur;
    uint64_t            rebind_at;
    int                 next;           /* hash chain */
} cli_t;

typedef struct {
    uint64_t  due;
    uint32_t  slot;
    uint32_t  cli;
    uint32_t  len;
} ent_t;

typedef struct {                        /* one direction */
    ent_t     *q;                       /* ring of NSLOTS */
    uint32_t  head, tail;
    uint64_t  rng;
    double    tat;                      /* when the link becomes idle, ns */
    uint64_t  in, out, bytes, loss, qdrop, toobig, nomem, senderr, rxovfl;
    uint64_t  late_sum, late_max, late100, late200, late1000;
    uint64_t  qmax;                     /* bytes */
} dir_t;

static uint8_t   *pool;
static uint32_t  *freel, nfree;
static cli_t     *cli;
static int       ncli, *hash;
static dir_t     dir[2];                /* 0: to the server, 1: to the client */
static int       lfd, ep, tport;
static uint32_t  lovfl;
static double    ns_per_byte, burst_ns;
static uint64_t  delay, qbytes = 256 << 10, rebind_ns, nrebind;
static uint64_t  loss_thr;
static unsigned  mtu = 1472;
static int64_t   real_off;              /* CLOCK_REALTIME - CLOCK_MONOTONIC */
static volatile sig_atomic_t  stop, dump;

static void on_stop(int s) { (void) s; stop = 1; }
static void on_dump(int s) { (void) s; dump = 1; }

static inline uint64_t
clk(clockid_t c)
{
    struct timespec  ts;
    clock_gettime(c, &ts);
    return (uint64_t) ts.tv_sec * 1000000000u + ts.tv_nsec;
}

#define now_ns()  clk(CLOCK_MONOTONIC)

static void
sync_clock(void)
{
    int       i;
    uint64_t  a, b, r, best = NEVER;

    for (i = 0; i < 5; i++) {
        a = now_ns(); r = clk(CLOCK_REALTIME); b = now_ns();
        if (b - a < best) {
            best = b - a;
            real_off = (int64_t) (r - (a + (b - a) / 2));
        }
    }
}

static inline uint64_t
rnd(uint64_t *s)                        /* splitmix64 */
{
    uint64_t  z = (*s += 0x9e3779b97f4a7c15u);
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9u;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebu;
    return z ^ (z >> 31);
}

static int
mksock(int port, int peer, uint32_t tag)
{
    int                 fd, on = 1, sz = 16 << 20;
    struct epoll_event  ev = { .events = EPOLLIN, .data.u32 = tag };
    struct sockaddr_in  a = { .sin_family = AF_INET, .sin_port = htons(port),
                              .sin_addr.s_addr = htonl(INADDR_LOOPBACK) };

    fd = socket(AF_INET, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd == -1) {
        return -1;
    }
    if (setsockopt(fd, SOL_SOCKET, SO_RCVBUFFORCE, &sz, sizeof(sz)) != 0) {
        setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &sz, sizeof(sz));
    }
    if (setsockopt(fd, SOL_SOCKET, SO_SNDBUFFORCE, &sz, sizeof(sz)) != 0) {
        setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &sz, sizeof(sz));
    }
    setsockopt(fd, SOL_SOCKET, SO_TIMESTAMPNS, &on, sizeof(on));
    setsockopt(fd, SOL_SOCKET, SO_RXQ_OVFL, &on, sizeof(on));
    if (bind(fd, (struct sockaddr *) &a, sizeof(a)) != 0) {
        goto fail;
    }
    if (peer) {
        a.sin_port = htons(peer);
        if (connect(fd, (struct sockaddr *) &a, sizeof(a)) != 0) {
            goto fail;
        }
    }
    if (epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev) != 0) {
        goto fail;
    }
    return fd;
fail:
    close(fd);
    return -1;
}

static int
find_cli(const struct sockaddr_in *a, uint64_t now)
{
    uint32_t  h = (ntohl(a->sin_addr.s_addr) * 2654435761u
                   ^ (uint32_t) ntohs(a->sin_port) * 40503u) % HASH;
    int       i, k;

    for (i = hash[h]; i != -1; i = cli[i].next) {
        if (cli[i].addr.sin_port == a->sin_port
            && cli[i].addr.sin_addr.s_addr == a->sin_addr.s_addr)
        {
            return i;
        }
    }
    if (ncli == NCLI) {
        return -1;
    }
    i = ncli;
    cli[i].addr = *a;
    for (k = 1; k < KEEP; k++) {
        cli[i].fd[k] = -1;
    }
    /* tag: 0 is the listen socket, else 1 + client * KEEP + index */
    cli[i].fd[0] = mksock(0, tport, 1 + i * KEEP);
    if (cli[i].fd[0] == -1) {
        perror("upstream socket");
        return -1;
    }
    cli[i].cur = 0;
    cli[i].rebind_at = rebind_ns ? now + rebind_ns : NEVER;
    cli[i].next = hash[h];
    hash[h] = i;
    ncli++;
    return i;
}

static uint64_t
do_rebind(uint64_t now)
{
    int       i, k, fd;
    uint64_t  next = NEVER;

    for (i = 0; i < ncli; i++) {
        if (cli[i].rebind_at <= now) {
            k = (cli[i].cur + 1) % KEEP;
            if (cli[i].fd[k] != -1) {
                close(cli[i].fd[k]);    /* KEEP - 1 rebinds ago */
                cli[i].fd[k] = -1;
            }
            fd = mksock(0, tport, 1 + i * KEEP + k);
            if (fd != -1) {
                cli[i].fd[k] = fd;
                cli[i].ovfl[k] = 0;
                cli[i].cur = k;
                nrebind++;
            } else {
                perror("rebind");
            }
            cli[i].rebind_at = now + rebind_ns;
        }
        if (cli[i].rebind_at < next) {
            next = cli[i].rebind_at;
        }
    }
    return next;
}

/* Puts one datagram on the link.  Returns 1 when the slot was taken. */
static inline int
enqueue(dir_t *d, uint32_t slot, uint32_t c, uint32_t len, int trunc,
    uint64_t ts)
{
    double    backlog, start;
    uint64_t  due;
    ent_t     *e;

    d->in++;
    if (loss_thr && (rnd(&d->rng) >> 1) < loss_thr) {
        d->loss++;
        return 0;
    }
    if (trunc || len > mtu) {
        d->toobig++;
        return 0;
    }
    due = ts;
    if (ns_per_byte > 0) {
        /* GCRA: tat - burst is when this packet may start. */
        start = d->tat - burst_ns;
        if (start < (double) ts) {
            start = ts;
        }
        backlog = (start - ts) / ns_per_byte;
        if (backlog + len + OVERHEAD > qbytes) {
            d->qdrop++;
            return 0;
        }
        if (backlog + len + OVERHEAD > d->qmax) {
            d->qmax = backlog + len + OVERHEAD;
        }
        if (d->tat < (double) ts) {
            d->tat = ts;
        }
        d->tat += (len + OVERHEAD) * ns_per_byte;
        /* sent when its last bit is out, or at once from the burst */
        due = d->tat - burst_ns > (double) ts ? d->tat - burst_ns : ts;
    }
    e = &d->q[d->tail++ % NSLOTS];
    e->due = due + delay;
    e->slot = slot;
    e->cli = c;
    e->len = len;
    return 1;
}

/* Reads one batch from fd into d.  c is the client, or -1: look it up. */
static int
rx(int fd, dir_t *d, int c, uint32_t *ovfl)
{
    static struct mmsghdr      m[BATCH];
    static struct iovec        iov[BATCH];
    static struct sockaddr_in  from[BATCH];
    static char                ctl[BATCH][128] __attribute__((aligned(16)));
    uint32_t                   slot[BATCH], back[BATCH];
    int                        i, n, k = 0, want, who;
    uint64_t                   now, ts;
    struct cmsghdr             *cm;
    struct timespec            t;

    want = nfree < BATCH ? (int) nfree : BATCH;
    if (want == 0) {                    /* pool is full: throw away */
        char  b[1];
        for (n = 0; n < BATCH && recv(fd, b, 1, MSG_TRUNC) >= 0; n++) {
            d->in++;
            d->nomem++;
        }
        return n;
    }
    for (i = 0; i < want; i++) {
        slot[i] = freel[nfree - 1 - i];
        iov[i].iov_base = pool + (size_t) slot[i] * SLOT;
        iov[i].iov_len = SLOT;
        m[i].msg_hdr = (struct msghdr) {
            .msg_name = c < 0 ? &from[i] : NULL,
            .msg_namelen = c < 0 ? sizeof(from[i]) : 0,
            .msg_iov = &iov[i], .msg_iovlen = 1,
            .msg_control = ctl[i], .msg_controllen = sizeof(ctl[i]),
        };
    }
    n = recvmmsg(fd, m, want, 0, NULL);
    if (n <= 0) {
        return 0;
    }
    nfree -= n;
    now = now_ns();

    for (i = 0; i < n; i++) {
        ts = now;
        for (cm = CMSG_FIRSTHDR(&m[i].msg_hdr); cm != NULL;
             cm = CMSG_NXTHDR(&m[i].msg_hdr, cm))
        {
            if (cm->cmsg_level != SOL_SOCKET) {
                continue;
            }
            if (cm->cmsg_type == SCM_TIMESTAMPNS) {
                memcpy(&t, CMSG_DATA(cm), sizeof(t));
                ts = (uint64_t) t.tv_sec * 1000000000u + t.tv_nsec - real_off;
                /* a clock step must not break the link */
                if (ts > now || now - ts > 1000000000) {
                    ts = now;
                }
            } else if (cm->cmsg_type == SO_RXQ_OVFL) {
                uint32_t  v;            /* total of this socket */
                memcpy(&v, CMSG_DATA(cm), sizeof(v));
                d->rxovfl += v - *ovfl;
                *ovfl = v;
            }
        }
        who = c < 0 ? find_cli(&from[i], now) : c;
        if (who < 0) {
            d->in++;
            d->nomem++;
        } else if (enqueue(d, slot[i], who, m[i].msg_len,
                           m[i].msg_hdr.msg_flags & MSG_TRUNC, ts))
        {
            continue;
        }
        back[k++] = slot[i];
    }
    for (i = 0; i < k; i++) {
        freel[nfree++] = back[i];
    }
    return n;
}

/* Sends everything that is due.  Runs of one client go in one sendmmsg. */
static int
tx(dir_t *d, int up, uint64_t now)
{
    static struct mmsghdr  m[BATCH];
    static struct iovec    iov[BATCH];
    ent_t                  *e;
    uint64_t               late;
    int                    n, i, r, fd, sent = 0;
    uint32_t               c;

    while (d->head != d->tail && d->q[d->head % NSLOTS].due <= now) {
        c = d->q[d->head % NSLOTS].cli;
        for (n = 0; n < BATCH && d->head + n != d->tail; n++) {
            e = &d->q[(d->head + n) % NSLOTS];
            if (e->due > now || (up && e->cli != c)) {
                break;
            }
            iov[n].iov_base = pool + (size_t) e->slot * SLOT;
            iov[n].iov_len = e->len;
            m[n].msg_hdr = (struct msghdr) {
                .msg_name = up ? NULL : &cli[e->cli].addr,
                .msg_namelen = up ? 0 : sizeof(struct sockaddr_in),
                .msg_iov = &iov[n], .msg_iovlen = 1,
            };
        }
        fd = up ? cli[c].fd[cli[c].cur] : lfd;
        for (i = 0; i < n; i += r) {
            r = sendmmsg(fd, m + i, n - i, 0);
            if (r <= 0) {               /* ECONNREFUSED etc: skip one */
                d->senderr++;
                r = 1;
            }
        }
        now = now_ns();
        for (i = 0; i < n; i++) {
            e = &d->q[(d->head + i) % NSLOTS];
            late = now > e->due ? now - e->due : 0;
            d->late_sum += late;
            if (late > d->late_max) {
                d->late_max = late;
            }
            d->late100 += late > 100000;
            d->late200 += late > 200000;
            d->late1000 += late > 1000000;
            d->out++;
            d->bytes += e->len;
            freel[nfree++] = e->slot;
        }
        d->head += n;
        sent += n;
        if (sent >= 4 * BATCH) {
            break;                      /* let the other direction work */
        }
    }
    return sent;
}

static void
report(void)
{
    int                       i;
    struct rusage             ru;
    static const char *const  nm[2] = { "to_server", "to_client" };

    getrusage(RUSAGE_SELF, &ru);
    printf("{\"tool\":\"udprelay\",\"clients\":%d,\"rebinds\":%lu", ncli, nrebind);
    for (i = 0; i < 2; i++) {
        dir_t  *d = &dir[i];
        printf(",\"%s\":{\"in\":%lu,\"out\":%lu,\"bytes_out\":%lu,"
               "\"drop_loss\":%lu,\"drop_queue\":%lu,\"drop_mtu\":%lu,"
               "\"drop_nomem\":%lu,\"send_err\":%lu,\"rcvbuf_ovfl\":%lu,"
               "\"in_flight\":%u,\"queue_max_bytes\":%lu,"
               "\"late_avg_us\":%.1f,\"late_max_us\":%.1f,"
               "\"late_over_100us\":%lu,\"late_over_200us\":%lu,"
               "\"late_over_1ms\":%lu}",
               nm[i], d->in, d->out, d->bytes, d->loss, d->qdrop, d->toobig,
               d->nomem, d->senderr, d->rxovfl, d->tail - d->head, d->qmax,
               d->out ? d->late_sum / 1e3 / d->out : 0.0, d->late_max / 1e3,
               d->late100, d->late200, d->late1000);
    }
    printf(",\"cpu_s\":%.3f}\n",
           ru.ru_utime.tv_sec + ru.ru_stime.tv_sec
           + (ru.ru_utime.tv_usec + ru.ru_stime.tv_usec) / 1e6);
    fflush(stdout);
}

static void *
xmap(size_t n)
{
    void  *p = mmap(NULL, n, PROT_READ | PROT_WRITE,
                    MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (p == MAP_FAILED) {
        perror("mmap");
        exit(1);
    }
    return p;
}

static double
num(const char *s, const char *name, double max)
{
    char    *e;
    double  v = strtod(s, &e);

    if (*s == '\0' || *e != '\0' || !(v >= 0 && v <= max)) {
        fprintf(stderr, "udprelay: bad value for --%s: %s\n", name, s);
        exit(2);
    }
    return v;
}

int
main(int argc, char **argv)
{
    static const struct option  lo[] = {
        { "delay-ms", 1, 0, 'd' }, { "loss", 1, 0, 'l' },
        { "rate-mbit", 1, 0, 'r' }, { "queue-kb", 1, 0, 'q' },
        { "burst-kb", 1, 0, 'b' }, { "mtu", 1, 0, 'm' },
        { "seed", 1, 0, 's' }, { "rebind-ms", 1, 0, 'n' },
        { "spin-us", 1, 0, 'u' }, { "busy", 0, 0, 'B' },
        { "fifo", 0, 0, 'F' }, { 0, 0, 0, 0 }
    };
    int                 o, ix, i, n, lport, busy = 0, fifo = 0, work;
    double              rate = 0, burst = 0;
    uint64_t            seed = 1, spin = 200000, now, next, rb = NEVER, resync;
    uint32_t            tag, c, k;
    struct epoll_event  ev[64];
    struct timespec     ts;
    struct rlimit       rl;

    while ((o = getopt_long(argc, argv, "", lo, &ix)) != -1) {
        if (o == '?') {
            return 2;
        }
#define N(max)  num(optarg, lo[ix].name, max)
        switch (o) {
        case 'd': delay = N(60000) * 1e6; break;
        case 'l': loss_thr = N(100) / 100 * 9223372036854775808.0; break;
        case 'r': rate = N(1e6); break;
        case 'q': qbytes = N(1e6) * 1024; break;
        case 'b': burst = N(1e6) * 1024; break;
        case 'm': mtu = N(SLOT); break;
        case 's': seed = N(1e15); break;
        case 'n': rebind_ns = N(1e9) * 1e6; break;
        case 'u': spin = N(1e6) * 1e3; break;
        case 'B': busy = 1; break;
        case 'F': fifo = 1; break;
        }
    }
    if (argc - optind != 2) {
        fprintf(stderr, "usage: udprelay LISTEN_PORT TARGET_PORT [--delay-ms D]"
                " [--loss PERCENT] [--rate-mbit R] [--queue-kb Q] [--seed S]"
                " [--rebind-ms N] [--burst-kb B] [--mtu M] [--spin-us U]"
                " [--busy] [--fifo]\n");
        return 2;
    }
    lport = atoi(argv[optind]);
    tport = atoi(argv[optind + 1]);
    if (rate > 0) {
        ns_per_byte = 8000.0 / rate;
        burst_ns = burst * ns_per_byte;
    }

    getrlimit(RLIMIT_NOFILE, &rl);
    rl.rlim_cur = rl.rlim_max;
    setrlimit(RLIMIT_NOFILE, &rl);
    prctl(PR_SET_TIMERSLACK, 1);
    if (fifo) {
        struct sched_param  sp = { .sched_priority = 1 };
        if (sched_setscheduler(0, SCHED_FIFO, &sp) != 0) {
            perror("SCHED_FIFO");
            return 1;
        }
    }

    pool = xmap((size_t) NSLOTS * SLOT);
    freel = xmap(NSLOTS * sizeof(*freel));
    cli = xmap(NCLI * sizeof(*cli));
    hash = xmap(HASH * sizeof(*hash));
    for (i = 0; i < 2; i++) {
        dir[i].q = xmap(NSLOTS * sizeof(ent_t));
        dir[i].rng = seed * 2 + i;
        rnd(&dir[i].rng);
        dir[i].rng ^= (uint64_t) i << 63;
    }
    for (nfree = 0; nfree < NSLOTS; nfree++) {
        freel[nfree] = NSLOTS - 1 - nfree;
    }
    memset(hash, 0xff, HASH * sizeof(*hash));

    ep = epoll_create1(EPOLL_CLOEXEC);
    lfd = mksock(lport, 0, 0);
    if (lfd == -1) {
        perror("listen socket");
        return 1;
    }
    signal(SIGTERM, on_stop);
    signal(SIGINT, on_stop);
    signal(SIGUSR1, on_dump);
    sync_clock();
    resync = now_ns() + 1000000000;
    fprintf(stderr, "ready udprelay %d -> %d\n", lport, tport);

    while (!stop) {
        if (dump) {
            dump = 0;
            report();
        }
        now = now_ns();
        if (now > resync) {
            sync_clock();
            resync = now + 1000000000;
        }
        if (rebind_ns && ncli && (rb == NEVER || rb <= now)) {
            rb = do_rebind(now);
        }
        work = tx(&dir[0], 1, now);
        work += tx(&dir[1], 0, now);

        next = rb < resync ? rb : resync;
        for (i = 0; i < 2; i++) {
            if (dir[i].head != dir[i].tail) {
                uint64_t  due = dir[i].q[dir[i].head % NSLOTS].due;
                due = due > spin ? due - spin : 0;
                next = due < next ? due : next;
            }
        }
        now = now_ns();
        next = (busy || work || next <= now) ? 0 : next - now;
        if (next) {
            ts.tv_sec = next / 1000000000;
            ts.tv_nsec = next % 1000000000;
            n = epoll_pwait2(ep, ev, 64, &ts, NULL);
        } else {
            n = epoll_wait(ep, ev, 64, 0);
        }
        for (i = 0; i < n; i++) {
            tag = ev[i].data.u32;
            if (tag == 0) {
                rx(lfd, &dir[0], -1, &lovfl);
                continue;
            }
            c = (tag - 1) / KEEP;
            k = (tag - 1) % KEEP;
            if (cli[c].fd[k] == -1) {
                continue;
            }
            if (ev[i].events & EPOLLERR) {      /* clear ECONNREFUSED */
                int        err;
                socklen_t  sl = sizeof(err);
                getsockopt(cli[c].fd[k], SOL_SOCKET, SO_ERROR, &err, &sl);
            }
            rx(cli[c].fd[k], &dir[1], c, &cli[c].ovfl[k]);
        }
    }
    report();
    return 0;
}
