/* nowait.c <file>: does pwritev2(RWF_NOWAIT) work for an O_APPEND file here? */
#define _GNU_SOURCE
#include <stdio.h>
#include <fcntl.h>
#include <errno.h>
#include <string.h>
#include <unistd.h>
#include <sys/uio.h>
int main(int c, char **v) {
    int fd = open(v[1], O_WRONLY | O_APPEND | O_CREAT | O_NONBLOCK, 0600);
    struct iovec iov = { "hello nowait\n", 13 };
    ssize_t n = pwritev2(fd, &iov, 1, -1, RWF_NOWAIT);
    printf("%s: pwritev2(RWF_NOWAIT) = %zd %s\n", v[1], n, n < 0 ? strerror(errno) : "ok");
    return 0;
}
