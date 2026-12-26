/* load PORT THREADS CONNS SECS KIND [USLEEP]
 * Closed loop, keep-alive.  KIND: min (short request) or real (browser-like headers).
 * USLEEP > 0: each thread sleeps that long after each poll round (part load).
 * Output: requests, bad answers, duration, latency percentiles in us (10 us steps, max 400 ms). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <poll.h>
#include <time.h>
#include <stdint.h>
#include <signal.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>
static int port, conns; static useconds_t pause_us; static volatile int stop;
static unsigned long total, bad; static unsigned long hist[40000]; static uint64_t worst;
static const char rq_min[] = "GET / HTTP/1.1\r\nHost: a\r\n\r\n";
static const char rq_real[] = "GET /shop/item/12345?id=12345&ref=home HTTP/1.1\r\nHost: www.example.com\r\n"
 "User-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36\r\n"
 "Accept: text/html,application/xhtml+xml;q=0.9,*/*;q=0.8\r\nAccept-Language: en-US,en;q=0.5\r\n"
 "Referer: https://www.example.com/shop/list?page=2\r\nCookie: session=0123456789abcdef\r\n\r\n";
static const char *rq; static size_t rql;
static pthread_mutex_t mt = PTHREAD_MUTEX_INITIALIZER;
static uint64_t now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
static int con(void){struct sockaddr_in a={.sin_family=AF_INET,.sin_port=htons(port)};a.sin_addr.s_addr=htonl(0x7f000001);
 int s=socket(AF_INET,SOCK_STREAM,0),o=1;if(connect(s,(void*)&a,sizeof a)){perror("connect");exit(1);}setsockopt(s,IPPROTO_TCP,TCP_NODELAY,&o,sizeof o);return s;}
static void *w(void *x){struct pollfd *p=calloc(conns,sizeof *p);uint64_t *t=calloc(conns,8),mx=0;unsigned long *h=calloc(40000,sizeof *h);
 char b[8192];unsigned long n=0,e=0;
 for(int i=0;i<conns;i++){p[i].fd=con();p[i].events=POLLIN;t[i]=now();if(write(p[i].fd,rq,rql)<0)e++;}
 while(!stop){int k=poll(p,conns,200);if(k<=0)continue;uint64_t c=now();
  for(int i=0;i<conns;i++)if(p[i].revents){ssize_t r=read(p[i].fd,b,sizeof b-1);
   if(r<=0){close(p[i].fd);p[i].fd=con();e++;}else{b[r]=0;if(strncmp(b,"HTTP/1.1 200",12))e++;else n++;
    uint64_t l=c-t[i];unsigned long u=l/10000;h[u<39999?u:39999]++;if(l>mx)mx=l;}
   t[i]=now();if(write(p[i].fd,rq,rql)<0)e++;}
  if(pause_us)usleep(pause_us);}
 /* drain the answers in flight, so that the number of requests is exact */
 for(int i=0;i<conns;i++){struct pollfd q={p[i].fd,POLLIN,0};if(poll(&q,1,5000)>0){ssize_t r=read(p[i].fd,b,sizeof b-1);if(r>0&&!strncmp(b,"HTTP/1.1 200",12))n++;else e++;}else e++;}
 pthread_mutex_lock(&mt);total+=n;bad+=e;for(int i=0;i<40000;i++)hist[i]+=h[i];if(mx>worst)worst=mx;pthread_mutex_unlock(&mt);return 0;}
static double pc(double q){unsigned long s=0,c=0;for(int i=0;i<40000;i++)s+=hist[i];for(int i=0;i<40000;i++){c+=hist[i];if(c>=s*q)return i*10.0;}return -1;}
int main(int c,char **v){signal(SIGPIPE,SIG_IGN);port=atoi(v[1]);int t=atoi(v[2]);conns=atoi(v[3]);double secs=atof(v[4]);
 if(!strcmp(v[5],"real")){rq=rq_real;rql=sizeof rq_real-1;}else{rq=rq_min;rql=sizeof rq_min-1;}
 if(c>6)pause_us=atoi(v[6]);
 pthread_t h[64];uint64_t a=now();for(int i=0;i<t;i++)pthread_create(h+i,0,w,0);usleep(secs*1e6);stop=1;for(int i=0;i<t;i++)pthread_join(h[i],0);
 double d=(now()-a)/1e9;
 printf("%lu %lu %.4f %.0f %.0f %.0f %.0f\n",total,bad,d,pc(.5),pc(.99),pc(.999),worst/1e3);}
