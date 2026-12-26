import re
# spinlock
p='src/nxt_spinlock.c'; s=open(p).read()
stat='''
#pragma GCC diagnostic ignored "-Wmissing-prototypes"
#define LS_N 512
typedef struct { void *volatile ra; volatile unsigned long calls, cont, ns, spins, yields, maxns; int kind; } ls_t;
ls_t nxt_ls[LS_N];
ls_t *nxt_ls_get(void *ra, int kind) {
    unsigned i = ((unsigned long) ra >> 2) % LS_N;
    for ( ;; i = (i + 1) % LS_N) {
        if (nxt_ls[i].ra == ra) return &nxt_ls[i];
        if (nxt_ls[i].ra == NULL) {
            if (__sync_bool_compare_and_swap(&nxt_ls[i].ra, NULL, ra)) { nxt_ls[i].kind = kind; return &nxt_ls[i]; }
            i = (i + LS_N - 1) % LS_N;
        }
    }
}
unsigned long nxt_ls_now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000UL + t.tv_nsec; }
void nxt_ls_wait(ls_t *l, unsigned long t0) {
    unsigned long d = nxt_ls_now() - t0;
    __sync_fetch_and_add(&l->cont, 1); __sync_fetch_and_add(&l->ns, d); if (d > l->maxns) l->maxns = d;
}
extern char __executable_start;
__attribute__((destructor)) static void nxt_ls_dump(void) {
    char n[128]; FILE *f; int i;
    snprintf(n, sizeof(n), "/tmp/ls/%d", (int) getpid());
    f = fopen(n, "w"); if (!f) return;
    for (i = 0; i < LS_N; i++) if (nxt_ls[i].ra) fprintf(f, "%c %lx %lu %lu %lu %lu %lu %lu\\n", nxt_ls[i].kind,
        (unsigned long) nxt_ls[i].ra - (unsigned long) &__executable_start - 1, nxt_ls[i].calls, nxt_ls[i].cont, nxt_ls[i].ns, nxt_ls[i].maxns, nxt_ls[i].spins, nxt_ls[i].yields);
    fclose(f);
}
'''
s=s.replace('#include <nxt_main.h>','#include <nxt_main.h>'+stat,1)
a=s.index('void\nnxt_thread_spin_lock('); b=s.index('nxt_bool_t\nnxt_thread_spin_trylock')
s=s[:a]+'''void
nxt_thread_spin_lock(nxt_thread_spinlock_t *lock)
{
    nxt_uint_t  n;
    unsigned long t0, sp = 0, y = 0;
    ls_t *l = nxt_ls_get(__builtin_return_address(0), 'S');
    __sync_fetch_and_add(&l->calls, 1);
    if (nxt_fast_path(nxt_atomic_try_lock(lock))) return;
    t0 = nxt_ls_now();
    for ( ;; ) {
        for (n = nxt_spinlock_count; n != 0; n--) {
            nxt_cpu_pause(); sp++;
            if (nxt_atomic_load(lock) == 0) break;
        }
        if (nxt_atomic_try_lock(lock)) break;
        if (n == 0) { nxt_thread_yield(); y++; }
    }
    nxt_ls_wait(l, t0);
    __sync_fetch_and_add(&l->spins, sp); __sync_fetch_and_add(&l->yields, y);
}


'''+s[b:]
open(p,'w').write(s)
p='src/nxt_thread_mutex.c'; s=open(p).read()
s=s.replace('#include <nxt_main.h>','''#include <nxt_main.h>
typedef struct { void *volatile ra; volatile unsigned long calls, cont, ns, spins, yields, maxns; int kind; } ls_t;
ls_t *nxt_ls_get(void *ra, int kind); unsigned long nxt_ls_now(void); void nxt_ls_wait(ls_t *l, unsigned long t0);''',1)
old='    err = pthread_mutex_lock(mtx);\n'
assert s.count(old)==1
s=s.replace(old,'''    {
    ls_t *l = nxt_ls_get(__builtin_return_address(0), 'M');
    __sync_fetch_and_add(&l->calls, 1);
    err = pthread_mutex_trylock(mtx);
    if (err == EBUSY) {
        unsigned long t0 = nxt_ls_now();
        err = pthread_mutex_lock(mtx);
        nxt_ls_wait(l, t0);
    }
    }
''')
open(p,'w').write(s)
