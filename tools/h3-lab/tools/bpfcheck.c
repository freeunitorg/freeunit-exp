/*
 * bpfcheck: may this process steer UDP datagrams between SO_REUSEPORT sockets?
 *
 * Attaches a classic BPF program that returns byte 1 of the datagram, sends
 * 100 datagrams and counts those that arrive at the right socket (about 50 if
 * the program is ignored).  Then it tries to load a trivial eBPF program.
 */
#include <arpa/inet.h>
#include <errno.h>
#include <linux/bpf.h>
#include <linux/filter.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <unistd.h>

int
main(void)
{
    int                 i, c, s[2], on = 1, right = 0;
    char                b[8] = { 0x40 };
    long                ret;
    socklen_t           len;
    union bpf_attr      attr;
    struct timeval      tv = { 0, 50000 };
    struct sockaddr_in  a = { .sin_family = AF_INET };
    struct sock_filter  f[] = {
        BPF_STMT(BPF_LD | BPF_B | BPF_ABS, 1),
        BPF_STMT(BPF_RET | BPF_A, 0),
    };
    struct sock_fprog   prog = { 2, f };
    struct bpf_insn     insns[] = {
        { .code = BPF_ALU64 | BPF_MOV | BPF_K },
        { .code = BPF_JMP | BPF_EXIT },
    };

    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    len = sizeof(a);

    for (i = 0; i < 2; i++) {
        s[i] = socket(AF_INET, SOCK_DGRAM, 0);

        if (s[i] == -1
            || setsockopt(s[i], SOL_SOCKET, SO_REUSEPORT, &on, sizeof(on)) != 0
            || setsockopt(s[i], SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv)) != 0
            || bind(s[i], (struct sockaddr *) &a, len) != 0
            || getsockname(s[i], (struct sockaddr *) &a, &len) != 0)
        {
            perror("socket");
            return 1;
        }
    }

    ret = setsockopt(s[0], SOL_SOCKET, SO_ATTACH_REUSEPORT_CBPF, &prog,
                     sizeof(prog));
    printf("uid %d, classic BPF: %s", (int) getuid(),
           ret != 0 ? strerror(errno) : "attached");

    for (i = 0; i < 100; i++) {
        c = socket(AF_INET, SOCK_DGRAM, 0);
        b[1] = i & 1;
        b[2] = i;

        if (c == -1
            || sendto(c, b, 3, 0, (struct sockaddr *) &a, len) != 3)
        {
            perror("sendto");
            return 1;
        }

        /* Skip datagrams of earlier rounds that went to the wrong socket. */
        while (recv(s[i & 1], b, sizeof(b), 0) == 3) {
            if (b[2] == i) {
                right++;
                break;
            }
        }

        close(c);
    }

    memset(&attr, 0, sizeof(attr));
    attr.prog_type = BPF_PROG_TYPE_SK_REUSEPORT;
    attr.insn_cnt = 2;
    attr.insns = (uintptr_t) insns;
    attr.license = (uintptr_t) "GPL";

    ret = syscall(SYS_bpf, BPF_PROG_LOAD, &attr, sizeof(attr));
    printf(", %d of 100 at the right socket; eBPF: %s\n", right,
           ret < 0 ? strerror(errno) : "loaded");

    return 0;
}
