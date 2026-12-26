#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <x86intrin.h>
int main(void){ struct timespec a,b; uint64_t t0,t1,s=0; int i,n=20000000;
 clock_gettime(CLOCK_MONOTONIC,&a); t0=__rdtsc();
 for(i=0;i<n;i++){ uint64_t x=__rdtsc(); s+=__rdtsc()-x; }
 t1=__rdtsc(); clock_gettime(CLOCK_MONOTONIC,&b);
 double ns=(b.tv_sec-a.tv_sec)*1e9+(b.tv_nsec-a.tv_nsec);
 printf("tsc_hz=%.0f ns_per_rdtsc=%.2f back-to-back delta cycles=%.1f\n",(t1-t0)/ns*1e9, ns/n/2, (double)s/n);
 clock_gettime(CLOCK_MONOTONIC,&a); for(i=0;i<n/4;i++){clock_gettime(CLOCK_MONOTONIC,&b);} 
 printf("clock_gettime ns=%.1f\n", ((b.tv_sec-a.tv_sec)*1e9+(b.tv_nsec-a.tv_nsec))/(n/4)); return 0; }
