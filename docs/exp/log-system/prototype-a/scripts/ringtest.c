/* Stress of the ring of src/nxt_access_log_writer.c: one producer, one consumer, random record sizes, a consumer that stalls.
 * The functions are cut out of the source by ringtest.sh, so the test runs the real code. */
#include <stdio.h>
#ifndef N
#define N 20000000UL
#endif
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#include <sched.h>
#include <unistd.h>
typedef unsigned char u_char; typedef intptr_t nxt_atomic_int_t; typedef uintptr_t nxt_atomic_uint_t; typedef volatile uintptr_t nxt_atomic_t;
typedef int nxt_int_t; enum { NXT_OK = 0, NXT_AGAIN = -2 };
#define nxt_slow_path(x) __builtin_expect((long)(x),0)
#define nxt_atomic_load(v) __atomic_load_n(v,__ATOMIC_RELAXED)
#define nxt_atomic_load_acquire(v) __atomic_load_n(v,__ATOMIC_ACQUIRE)
#define nxt_atomic_store(v,n) __atomic_store_n(v,n,__ATOMIC_RELAXED)
#define nxt_atomic_store_release(v,n) __atomic_store_n(v,n,__ATOMIC_RELEASE)
#define nxt_atomic_fetch_add(v,n) __sync_fetch_and_add(v,n)
#define nxt_atomic_cmp_set(l,c,s) __sync_bool_compare_and_swap(l,c,s)
#define nxt_min(a,b) ((a)<(b)?(a):(b))
typedef struct { nxt_atomic_t tail,pad; nxt_atomic_uint_t base,head_seen,skip; uint8_t restart; nxt_atomic_t head __attribute__((aligned(64))); nxt_atomic_t kicked,waiters; size_t size; u_char *start; } nxt_access_log_ring_t;
static struct { nxt_atomic_t idle; } nxt_access_log_thread; static void nxt_access_log_wake(void) {}
#include "/tmp/ring_cut.c"
static nxt_access_log_ring_t R; static volatile int done; static unsigned long made, drops;
static void *producer(void *x) { unsigned s = 7; uint32_t seq = 0; for (unsigned long i = 0; i < N; i++) {
  size_t n = 8 + rand_r(&s) % ((rand_r(&s) % 50 == 0) ? 30000 : 400); u_char *p = nxt_access_log_ring_reserve(&R, n + rand_r(&s) % 900);
  if (!p) { drops++; if (drops % 64 == 0) sched_yield(); continue; }
  uint32_t l = n; memcpy(p, &l, 4); memcpy(p + 4, &seq, 4); memset(p + 8, (u_char) seq, n - 8); seq++; made++; nxt_access_log_ring_commit(&R, n);
  if (i % 100000 == 0) usleep(200); } done = 1; return 0; }
int main(void) { R.size = 65536; R.start = malloc(R.size); R.pad = -1; pthread_t t; uint32_t want = 0; unsigned long got = 0, stalls = 0; pthread_create(&t, 0, producer, 0);
 u_char part[70000]; size_t have = 0; unsigned s = 3; nxt_atomic_uint_t head = 0;
 for (;;) { int d = done; u_char *p; size_t n = nxt_access_log_ring_chunk(&R, &p, &head); if (!n) { if (d) break; continue; }
  if (rand_r(&s) % 4 == 0) n = 1 + rand_r(&s) % n; /* a short write */
  memcpy(part + have, p, n); have += n; head += n; nxt_atomic_store_release(&R.head, head);
  size_t o = 0; while (have - o >= 8) { uint32_t l, q; memcpy(&l, part + o, 4); memcpy(&q, part + o + 4, 4);
   if (q != want || l < 8 || l > 31000) { printf("CORRUPT seq %u want %u len %u\n", q, want, l); return 1; } if (have - o < l) break;
   for (uint32_t k = 8; k < l; k++) if (part[o + k] != (u_char) q) { printf("CORRUPT byte of %u\n", q); return 1; } o += l; want++; got++; }
  memmove(part, part + o, have - o); have -= o; if (rand_r(&s) % 2000 == 0) { usleep(300); stalls++; } }
 pthread_join(t, 0); printf("records %lu read %lu dropped %lu stalls %lu left %zu: %s\n", made, got, drops, stalls, have, made == got && !have ? "ok" : "BAD"); return made != got; }
