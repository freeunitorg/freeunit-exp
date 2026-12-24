/* Standalone host: lab-<backend> PORT CERT KEY [seconds]; answers at once. */
#include "lab.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static volatile int  stop;
static lab_srv_t     *srv;

static void on_sig(int s) { (void) s; stop = 1; }

static void
on_request(void *arg, lab_req_t *req)
{
    (void) arg;
    lab_backend.respond(srv, req, 200);
}

static int
envi(const char *n, int d)
{
    char  *e = getenv(n);
    return e ? atoi(e) : d;
}

int
main(int argc, char **argv)
{
    lab_conf_t  c = { 0 };

    if (argc < 4) {
        fprintf(stderr, "usage: %s PORT CERT KEY\n", argv[0]);
        return 2;
    }
    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    lab_util_init();
    c.fd = lab_udp_socket(atoi(argv[1]), envi("LAB_REUSEPORT", 0));
    if (c.fd == -1) {
        perror("socket");
        return 1;
    }
    c.cert = argv[2];
    c.key = argv[3];
    c.gso = envi("LAB_GSO", 1);
    c.gro = envi("LAB_GRO", 1);
    c.rx_budget = envi("LAB_BUDGET", 16);
    c.on_request = on_request;
    srv = lab_backend.create(&c);
    if (srv == NULL) {
        fprintf(stderr, "create failed\n");
        return 1;
    }
    fprintf(stderr, "ready %s\n", lab_backend.name);
    lab_loop_run(&lab_backend, srv, c.fd, -1, NULL, NULL, envi("LAB_MS", 0),
                 &stop);
    lab_dump_stats(&lab_backend, srv, "exit");
    lab_backend.destroy(srv);
    return 0;
}
