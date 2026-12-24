/* LD_PRELOAD: every 3rd sendmmsg() fails with EAGAIN, others send at most 2;
 */
#define _GNU_SOURCE
#include <errno.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

int
sendmmsg(int fd, struct mmsghdr *v, unsigned n, int fl)
{
    static unsigned  k;

    if (++k % 3 == 0) {
        errno = EAGAIN;
        return -1;
    }
    return syscall(SYS_sendmmsg, fd, v, n > 2 ? 2 : n, fl);
}
