#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <poll.h>
#include <time.h>
#include <arpa/inet.h>
#include <sys/socket.h>
static int port, conns, secs; static volatile int stop; static unsigned long total, bad;
static const char rq[]="GET / HTTP/1.1\r\nHost: a\r\n\r\n";
static int con(void){struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(port)};a.sin_addr.s_addr=htonl(0x7f000001);int s=socket(AF_INET,SOCK_STREAM,0);if(connect(s,(void*)&a,sizeof a)){perror("connect");exit(1);}return s;}
static void*w(void*x){struct pollfd p[1024];char b[8192];unsigned long n=0,e=0;for(int i=0;i<conns;i++){p[i].fd=con();p[i].events=POLLIN;if(write(p[i].fd,rq,sizeof rq-1)<0)e++;}
while(!stop){if(poll(p,conns,200)<=0)continue;for(int i=0;i<conns;i++)if(p[i].revents){ssize_t r=read(p[i].fd,b,sizeof b-1);if(r<=0){close(p[i].fd);p[i].fd=con();e++;}else{b[r]=0;if(strncmp(b,"HTTP/1.1 200",12))e++;else n++;}if(write(p[i].fd,rq,sizeof rq-1)<0)e++;}}
__sync_fetch_and_add(&total,n);__sync_fetch_and_add(&bad,e);return 0;}
int main(int c,char**v){port=atoi(v[1]);int t=atoi(v[2]);conns=atoi(v[3]);secs=atoi(v[4]);pthread_t h[64];for(int i=0;i<t;i++)pthread_create(h+i,0,w,0);sleep(secs);stop=1;for(int i=0;i<t;i++)pthread_join(h[i],0);printf("rps %lu bad %lu\n",total/secs,bad);}
