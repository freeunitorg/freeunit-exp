/*
 * h1probe: latency of one HTTP/1.1 keep-alive connection, plain TCP.
 *
 *   h1probe [-i MS] [-t SEC] [-b] [-o FILE] [-s SIZE] HOST PORT PATH
 *     -i MS     interval between requests (default 5, fractions allowed)
 *     -t SEC    duration (default 5)
 *     -b        busy: poll instead of blocking, no wakeup time in the numbers
 *               (uses one core)
 *     -s SIZE   expected body size; default: the number in a path like /100
 *     -o FILE   every sample: send time in us since start, latency in us
 *
 * Requests go out on a fixed schedule.  When an answer takes longer than the
 * interval, the next request leaves late and its latency counts from the
 * scheduled time, so a stalled server is not hidden (no coordinated
 * omission).  "raw_*" counts from the real send time.
 * Exit code 1 and "ok":false on any status but 200, short body or close.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static char  buf[1 << 20];
static int   busy;

static uint64_t
now_ns(void)
{
    struct timespec  ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t) ts.tv_sec * 1000000000u + ts.tv_nsec;
}

static int
fail(const char *why, size_t n)
{
    printf("{\"tool\":\"h1probe\",\"ok\":false,\"error\":\"%s\",\"n\":%zu}\n",
           why, n);
    return 1;
}

static ssize_t
get(int fd, char *p, size_t n)
{
    ssize_t  r;
    do {
        r = recv(fd, p, n, busy ? MSG_DONTWAIT : 0);
    } while (r == -1 && (errno == EINTR
                         || (busy && (errno == EAGAIN || errno == EWOULDBLOCK))));
    return r;
}

/* Reads one response.  NULL is good, else the reason. */
static const char *
response(int fd, long want)
{
    size_t   have = 0;
    ssize_t  r;
    char     *end, *p;
    long     clen = -1, body;
    int      chunked = 0;

    for (;;) {
        if (have == sizeof(buf) - 1) {
            return "header too big";
        }
        r = get(fd, buf + have, sizeof(buf) - 1 - have);
        if (r == 0) {
            return "connection closed";
        }
        if (r < 0) {
            return errno == EAGAIN ? "timeout" : strerror(errno);
        }
        have += r;
        buf[have] = '\0';
        end = strstr(buf, "\r\n\r\n");
        if (end != NULL) {
            break;
        }
    }
    end += 4;
    if (strncmp(buf, "HTTP/1.1 200", 12) != 0) {
        return "status is not 200";
    }
    for (p = strstr(buf, "\r\n"); p != NULL && p + 4 < end;
         p = strstr(p + 2, "\r\n"))
    {
        if (strncasecmp(p + 2, "content-length:", 15) == 0) {
            clen = atol(p + 17);
        } else if (strncasecmp(p + 2, "transfer-encoding: chunked", 26) == 0) {
            chunked = 1;
        } else if (strncasecmp(p + 2, "connection: close", 17) == 0) {
            return "server closes the connection";
        }
    }
    body = buf + have - end;

    if (chunked) {
        /* One request is in flight, so the last chunk ends the stream. */
        char    tail[7];
        size_t  t = body < 7 ? body : 7;
        memcpy(tail, buf + have - t, t);
        while (!((t == 7 && memcmp(tail, "\r\n0\r\n\r\n", 7) == 0)
                 || (body == 5 && memcmp(tail, "0\r\n\r\n", 5) == 0)))
        {
            r = get(fd, buf, sizeof(buf));
            if (r <= 0) {
                return "connection closed in a chunked body";
            }
            body += r;
            if (r >= 7) {
                memcpy(tail, buf + r - 7, 7);
                t = 7;
            } else {
                size_t  k = t + r > 7 ? 7 - (size_t) r : t;
                memmove(tail, tail + t - k, k);
                memcpy(tail + k, buf, r);
                t = k + r;
            }
        }
        return NULL;                    /* size is not checked */
    }
    if (clen < 0) {
        return "no content-length";
    }
    if (want >= 0 && clen != want) {
        return "wrong content-length";
    }
    while (body < clen) {
        r = get(fd, buf, sizeof(buf));
        if (r <= 0) {
            return "short body";
        }
        body += r;
    }
    return body == clen ? NULL : "extra bytes after the body";
}

static int
cmp(const void *a, const void *b)
{
    uint64_t  x = *(const uint64_t *) a, y = *(const uint64_t *) b;
    return (x > y) - (x < y);
}

static void
pct(const char *pre, uint64_t *v, size_t n)
{
    static const double       q[] = { .5, .9, .99, .999 };
    static const char *const  nm[] = { "p50", "p90", "p99", "p99.9" };
    size_t                    i, k;
    double                    sum = 0;

    qsort(v, n, sizeof(*v), cmp);
    for (i = 0; i < 4; i++) {
        k = (size_t) (q[i] * n + 0.999999);     /* nearest rank */
        k = k > 0 ? k - 1 : 0;
        printf(",\"%s%s\":%.1f", pre, nm[i], v[k < n ? k : n - 1] / 1e3);
    }
    for (i = 0; i < n; i++) {
        sum += v[i];
    }
    printf(",\"%smax\":%.1f,\"%smean\":%.1f", pre, v[n - 1] / 1e3, pre,
           sum / n / 1e3);
}

int
main(int argc, char **argv)
{
    int                 o, fd, on = 1;
    long                want = -1;
    double              ims = 5, sec = 5;
    char                req[1024], *e;
    const char          *path, *err = NULL, *out = NULL;
    size_t              n = 0, max, late = 0, i;
    uint64_t            t0, step, due, now, t1, *lat, *raw, *at;
    struct timespec     ts;
    struct timeval      tv = { 10, 0 };
    struct sockaddr_in  a = { .sin_family = AF_INET };

    while ((o = getopt(argc, argv, "i:t:bo:s:")) != -1) {
        switch (o) {
        case 'i': ims = atof(optarg); break;
        case 't': sec = atof(optarg); break;
        case 'b': busy = 1; break;
        case 'o': out = optarg; break;
        case 's': want = atol(optarg); break;
        default: argc = 0; break;
        }
    }
    if (argc - optind != 3 || ims <= 0 || sec <= 0
        || inet_pton(AF_INET, argv[optind], &a.sin_addr) != 1)
    {
        fprintf(stderr, "usage: h1probe [-i MS] [-t SEC] [-b] [-s SIZE]"
                " [-o FILE] IPV4 PORT PATH\n");
        return 2;
    }
    a.sin_port = htons(atoi(argv[optind + 1]));
    path = argv[optind + 2];
    if (want < 0 && path[0] == '/' && path[1] != '\0') {
        want = strtol(path + 1, &e, 10);
        if (*e != '\0') {
            want = -1;
        }
    }
    prctl(PR_SET_TIMERSLACK, 1);
    step = ims * 1e6;
    max = sec * 1000 / ims + 2;
    lat = malloc(max * 8); raw = malloc(max * 8); at = malloc(max * 8);
    if (lat == NULL || raw == NULL || at == NULL) {
        return fail("no memory", 0);
    }

    fd = socket(AF_INET, SOCK_STREAM, 0);
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof(on));
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    if (connect(fd, (struct sockaddr *) &a, sizeof(a)) != 0) {
        return fail(strerror(errno), 0);
    }
    o = snprintf(req, sizeof(req), "GET %s HTTP/1.1\r\nHost: localhost\r\n\r\n",
                 path);
    if (o >= (int) sizeof(req)) {
        return fail("path too long", 0);
    }

    /* The first exchange warms the connection and is not counted. */
    if (send(fd, req, o, 0) != o || (err = response(fd, want)) != NULL) {
        return fail(err ? err : "send", 0);
    }

    t0 = now_ns() + step;
    for (due = t0; due < t0 + (uint64_t) (sec * 1e9) && n < max; due += step) {
        now = now_ns();
        i = now > due;                  /* the last answer came too late */
        if (now + 60000 < due) {
            /* sleep to 60 us before the time, then spin */
            t1 = due - 60000;
            ts.tv_sec = t1 / 1000000000;
            ts.tv_nsec = t1 % 1000000000;
            clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL);
        }
        while ((now = now_ns()) < due) { }

        if (send(fd, req, o, MSG_NOSIGNAL) != o) {
            return fail("send", n);
        }
        err = response(fd, want);
        t1 = now_ns();
        if (err != NULL) {
            return fail(err, n);
        }
        at[n] = now - t0;
        raw[n] = t1 - now;
        lat[n] = i ? t1 - due : raw[n];
        late += i;
        n++;
    }
    if (out != NULL) {
        FILE  *f = fopen(out, "w");
        if (f == NULL) {
            return fail("cannot write the sample file", n);
        }
        for (i = 0; i < n; i++) {
            fprintf(f, "%.1f\t%.1f\n", at[i] / 1e3, lat[i] / 1e3);
        }
        fclose(f);
    }
    printf("{\"tool\":\"h1probe\",\"ok\":true,\"n\":%zu,\"interval_ms\":%g,"
           "\"behind_schedule\":%zu,\"unit\":\"us\"", n, ims, late);
    pct("", lat, n);
    pct("raw_", raw, n);
    printf("}\n");
    return 0;
}
