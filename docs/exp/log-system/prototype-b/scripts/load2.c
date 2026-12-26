/*
 * load2.c: locks/load.c with a latency histogram.
 * Usage: load2 <port> <threads> <connections per thread> <seconds>
 * Closed loop, keep-alive, one request in flight for each connection.
 * Prints: rps N bad M p50_us A p99_us B p999_us C max_us D
 * The latency is from the write() of a request to the read() of its answer.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <poll.h>
#include <time.h>
#include <stdint.h>
#include <arpa/inet.h>
#include <sys/socket.h>

#define NB 20000            /* buckets of 5 us: up to 100 ms */
static int port, conns, secs; static volatile int stop;
static unsigned long total, bad, hist[NB + 1], maxus;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static const char rq[] = "GET / HTTP/1.1\r\nHost: a\r\n\r\n";

static inline uint64_t now_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ULL + t.tv_nsec; }

static int con(void) {
    struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(port) };
    a.sin_addr.s_addr = htonl(0x7f000001);
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (connect(s, (void *) &a, sizeof a)) { perror("connect"); exit(1); }
    return s;
}

static void *w(void *x) {
    struct pollfd p[1024]; uint64_t t0[1024]; char b[8192];
    unsigned long n = 0, e = 0, mx = 0, *h = calloc(NB + 1, sizeof(unsigned long));
    for (int i = 0; i < conns; i++) { p[i].fd = con(); p[i].events = POLLIN; t0[i] = now_ns(); if (write(p[i].fd, rq, sizeof rq - 1) < 0) e++; }
    while (!stop) {
        if (poll(p, conns, 200) <= 0) continue;
        uint64_t t = now_ns();
        for (int i = 0; i < conns; i++) if (p[i].revents) {
            ssize_t r = read(p[i].fd, b, sizeof b - 1);
            if (r <= 0) { close(p[i].fd); p[i].fd = con(); e++; }
            else { b[r] = 0; if (strncmp(b, "HTTP/1.1 200", 12)) e++; else { n++; uint64_t us = (t - t0[i]) / 1000; if (us > mx) mx = us; us /= 5; h[us < NB ? us : NB]++; } }
            t0[i] = now_ns();
            if (write(p[i].fd, rq, sizeof rq - 1) < 0) e++;
        }
    }
    pthread_mutex_lock(&mu); total += n; bad += e; if (mx > maxus) maxus = mx; for (int i = 0; i <= NB; i++) hist[i] += h[i]; pthread_mutex_unlock(&mu);
    return 0;
}

static unsigned long pct(double q) { unsigned long c = 0, t = (unsigned long) (total * q); for (int i = 0; i <= NB; i++) { c += hist[i]; if (c >= t) return (unsigned long) i * 5; } return NB * 5; }

int main(int c, char **v) {
    port = atoi(v[1]); int t = atoi(v[2]); conns = atoi(v[3]); secs = atoi(v[4]); pthread_t h[64];
    for (int i = 0; i < t; i++) pthread_create(h + i, 0, w, 0);
    sleep(secs); stop = 1;
    for (int i = 0; i < t; i++) pthread_join(h[i], 0);
    printf("rps %lu bad %lu p50_us %lu p99_us %lu p999_us %lu max_us %lu total %lu\n", total / secs, bad, pct(0.50), pct(0.99), pct(0.999), maxus, total);
}
