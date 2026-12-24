/*
 * nobpf EPERM|silent COMMAND [ARGUMENTS]
 *
 * Runs a command where setsockopt(SO_ATTACH_REUSEPORT_CBPF) does not work:
 * it fails with EPERM, as under a strict seccomp profile, or reports success
 * and does nothing.
 */
#include <errno.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

int
main(int argc, char **argv)
{
    /* The low half of the argument is first on a little-endian machine. */
    struct sock_filter  f[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SYS_setsockopt, 0, 3),
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS,
                 offsetof(struct seccomp_data, args[2])),
        BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, SO_ATTACH_REUSEPORT_CBPF, 0, 1),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | EPERM),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog   prog = { sizeof(f) / sizeof(f[0]), f };

    if (argc < 3) {
        fprintf(stderr, "usage: nobpf EPERM|silent COMMAND [ARGUMENTS]\n");
        return 2;
    }

    if (strcmp(argv[1], "silent") == 0) {
        f[4].k = SECCOMP_RET_ERRNO;
    }

    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0
        || prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog) != 0)
    {
        perror("prctl");
        return 1;
    }

    execvp(argv[2], argv + 2);
    perror(argv[2]);
    return 1;
}
