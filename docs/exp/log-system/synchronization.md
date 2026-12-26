# Synchronization in FreeUnit

Status: draft. Code base: master `6c39190c`, 2026-12-26.

This page is a map. It lists each lock, atomic and lock-free queue of the
server and of libunit: what it protects, what may run while it is held, how
often it is taken and what it costs. Change this page in the same pull
request as the code.

An anchor is a function name, never a line number. A number has a commit and
a method. A statement that nobody measured is marked "not measured".

## Summary

- No lock is shared between processes. Processes use lock-free queues and
  bitmaps in shared memory, and a message on a socket as the doorbell.
- FreeUnit makes no `futex()` call of its own. libc uses it for a mutex, a
  condition variable and a semaphore under contention.
- The spinlocks had no contended acquisition in the measured load.
- `access_log->mutex` costs the most: it is held during `write()`.
- `app->mutex` is next: three acquisitions for each application request.

## Rules

1. An engine thread serves many connections. Do not block it: no slow system
   call under a lock that other engines take. The access log breaks this rule
   today, see S1.
2. Use a spinlock only for a few instructions. No system call, no allocation
   and no second lock under it.
3. Do not put a lock in shared memory. An application process can end at any
   instruction and is not trusted. It would leave the lock taken.
4. Bound each retry loop on shared memory that an application can write.
5. Work for another engine goes through `nxt_event_engine_post()`. Reset
   `work->next` before the post. An item that is posted twice becomes its own
   successor, and the engine loops for ever.
6. `rt->processes_mutex` is a leaf. Take no lock while you hold it, and drop
   no port or process reference: that drop takes the same mutex.
7. The layout of the shared memory is an ABI. `tools/perf/layout-check.sh`
   checks it.

## Primitives

| Primitive | Implementation | When a thread must wait |
| --- | --- | --- |
| `nxt_thread_spinlock_t` | compare-and-set of 0 to 1, `nxt_spinlock.c` | up to 1000 loads with a pause, then `sched_yield()`, repeated without a limit. With one CPU there is no spin, only the yield. A cgroup CPU limit counts |
| `nxt_thread_mutex_t` | pthread mutex, type `ERRORCHECK` | sleeps in the kernel. A second lock by the owner returns an error |
| libunit mutexes | pthread mutex, default type | sleeps in the kernel. A second lock by the owner blocks for ever |
| `nxt_sem_t` | POSIX semaphore, or a mutex and a condition variable without `sem_timedwait()` | only the thread pool uses it, and nothing posts work to the pool in a normal run |
| `nxt_atomic_*` | `__sync_*` for read-modify-write, `__atomic_*` for loads and stores | does not wait |
| `nxt_nncq`, `nxt_app_nncq` | rings with a cycle number in each entry | bounded retries |

## Locks of the server

"Per request" is for a small request with a small response. It is the count
of the measured run.

| Lock | Kind | Protects | Under the lock | Taken |
| --- | --- | --- | --- | --- |
| `app->mutex` | mutex | request lists, port lists, process counters and the idle state of one application | list, hash and counter operations; at the end of a process also one post for each waiting request (S2) | 3 per application request |
| `access_log->mutex` | mutex | the order of records, the torn line and the loss marker | `write()`, at most three calls each for the repair, the marker and the record | 1 per logged request |
| `access_log->lock` | spin | counters of lost records | one load or add | 1 per logged request |
| `mmaps->mutex` | mutex | outgoing shared memory segments | search of a free chunk; the creation of a segment (S4) | 1 per buffer in shared memory |
| `process->incoming.mutex` | mutex | incoming segments of a process | array operations | 1 per message in shared memory |
| `rt->processes_mutex` | mutex | the process hash, the last reference to a process, the unlink of a port | hash and list operations | 1 per message in shared memory |
| `port->write_mutex` | mutex | the queue of messages that wait for the socket | list operations; `sendmsg()` is outside | 1 per message through the socket, 0.3 to 0.5 per request |
| `lwq->lock` | spin | work that is posted to another engine | link or unlink of a list | 1 per post and 1 per wakeup |
| `router->lock` | spin | reference counts of configurations, listen sockets and access logs | counter or list operations | configuration change |
| `mod->lock` | spin | the rate limit of repeated log lines | counters | per limited log line |

### Fields of `app->mutex` that belong together

Do not split this mutex without a model. These fields make one decision, and
#1102, #1103 and #1111 were races between them:

- the port hash, `ports`, `idle_ports`, `spare_ports`, `idle_processes`
- `processes`, `pending_processes`, `requeue_pending`, `resend_pending`,
  `active_requests`
- `ack_waiting_req`, `requeue_req` and the reference that a request in them
  holds

## Locks of libunit

| Lock | Protects |
| --- | --- |
| `lib->mutex` | processes, ports and contexts of the library |
| `ctx_impl->mutex` | free lists, active requests, waiting messages of a context |
| `lib->incoming.mutex`, `lib->outgoing.mutex` | shared memory segments |
| slot locks of the close log | one record of `nxt_unit_close_impl()`; a spin with no limit and no yield |

In a process with one thread no other thread can hold these locks. An
uncontended lock needs no system call.

A context sleeps in `poll()` on two sockets: its own port and the shared port
of the application.

## Lock order

Left is taken first.

| Order | Where |
| --- | --- |
| `app->mutex`, `rt->processes_mutex` | the last reference to a port or a process is dropped under `app->mutex`, see the comment in `nxt_process_use()` |
| `app->mutex`, `lwq->lock` | posts in `nxt_router_app_port_close()` |
| `access_log->mutex`, `access_log->lock` | `nxt_router_access_log_mark_lost()` |
| `lib->mutex`, `ctx_impl->mutex` | `nxt_unit_ctx_unpark_req()` |

This table comes from reading. No tool checks it yet.

## Synchronization between processes

| Object | Operation | If a process ends in the middle |
| --- | --- | --- |
| port queue, application queue | compare-and-set on the entry publishes the message, then the index moves | the ring stays usable. A slot that was taken and not published is lost |
| chunk map of a segment | compare-and-set on a 64-bit word | the chunk stays busy until the segment is released |
| `notified` of the application queue | with one reader, only a change from 0 to 1 sends the doorbell | - |

Why no futex here: the router waits in epoll or kqueue, and these cannot wait
on a futex word. A process of an application waits on two sockets, so a futex
would need a second wait. The gain would be one system call for a wakeup, and
a busy queue with one reader needs no doorbell already.

## Language modules

| Module | Mechanism | Note |
| --- | --- | --- |
| Python | GIL released while the process waits for a request | the GIL is held in `nxt_unit_response_write()`. That call can wait for shared memory, and then all threads wait (S5) |
| Ruby | GVL released for the wait and for each write of a body part | - |
| Perl, Java | one thread and one context for each worker thread | the Java WebSocket code uses monitors |
| PHP | one thread, no lock | - |
| Go | `sync.Mutex`, `sync.RWMutex`, `sync.Cond` | one mutex pair for each `Write()` |
| Wasm component | `Mutex` and `Condvar` of the epoch ticker | the ticker sleeps when no request runs |
| OpenTelemetry | `RwLock` read for each span | - |

## Measurements

Commit `6c39190c`, Linux x86-64, 4 CPUs in a virtual machine, release build
with `-O2`. The load client has 3 threads with 40 keep-alive connections each
and runs on the same 4 CPUs. So a waiting time also contains time without a
CPU. Each run is 8 seconds. No answer was wrong.

### Contention

One run for each column, with counters in the lock functions. The value is the
part of the acquisitions that had to wait.

| Lock, function | static, 4 threads, log | application, 4 threads, log | application, 16 threads, log |
| --- | --- | --- | --- |
| `access_log->mutex`, `nxt_router_access_log_record` | 9.2 % | 3.3 % | 6.8 % |
| `app->mutex`, `nxt_router_app_port_release` | - | 4.8 % | 6.3 % |
| `app->mutex`, `nxt_router_app_port_get` | - | 4.2 % | 6.0 % |
| `app->mutex`, `nxt_router_req_headers_ack_handler` | - | 3.8 % | 5.1 % |
| `mmaps->mutex`, `nxt_port_mmap_get` | - | 0.8 % | 1.0 % |
| `rt->processes_mutex`, `nxt_runtime_process_ref` | - | 0.2 % | 0.3 % |
| `process->incoming.mutex`, `nxt_port_get_port_incoming_mmap` | - | 0.1 % | 0.1 % |
| all spinlocks | 0 | 0 | 0 |

Total waiting time of all threads for `access_log->mutex`: 11.7 s of 32 thread
seconds in the static run with 4 threads.

### Cost of the access log

Build without counters, default text format, log on a container file system.
Median of 3 alternated runs, and the range.

| Load | Requests/s, no log | Requests/s, log | Cost |
| --- | --- | --- | --- |
| static, 1 thread | 166,106 (165,381 to 166,707) | 146,682 (146,121 to 147,909) | 12 % |
| static, 4 threads | 369,742 (329,040 to 386,776) | 263,618 (247,273 to 278,962) | 29 % |
| static, 8 threads | 300,166 (282,333 to 307,218) | 272,014 (263,784 to 279,123) | 9 % |
| Python WSGI, 4 threads | 142,621 (138,208 to 149,253) | 134,692 (125,117 to 134,840) | 6 % |

With 1 thread nobody waits for the mutex, so 12 % is the cost to build and
write the record.

### Not measured

- more than 4 CPUs, more than one CPU socket
- arm64, musl, FreeBSD, macOS
- a slow or stopped disk
- TLS, proxy, WebSocket, large bodies
- the languages other than Python

## Findings and proposals

| Id | Finding | Proposal | Size | State |
| --- | --- | --- | --- | --- |
| S1 | `write()` of the access log runs under a mutex on an engine thread. A stopped disk stops each engine that logs, and at a log rotation also the main engine of the router | write in batches, or in a writer thread. A study with a prototype is in progress | open | open |
| S2 | `nxt_router_app_port_close()` posts each waiting request under `app->mutex` | make a local list under the lock and post after it. Needs a check in the model | S | open |
| S3 | nothing posts work to the thread pool in a normal run | remove the worker part, keep the shutdown part | S | open |
| S4 | `nxt_port_mmap_get()` creates a segment under `mmaps->mutex` | create it outside, then insert | M | open |
| S5 | Python holds the GIL while a response waits for shared memory | first try a write that does not block, release the GIL for the rest | S | open |
| S6 | `nxt_port_mmap_chk_set_chunk_busy()` retries without a limit on a word that the application can write (rule 4) | add a limit | S | open |
| S7 | `nxt_runtime_thread_pool_create()` returns success when the pool was not created. The array keeps a value that was not set, and the shutdown reads it. Only without memory | return an error and set the slot | S | open |

### Examined, no change proposed

- The spinlocks: no contention was seen. A mutex would cost the same without
  contention.
- A lock-free list for `nxt_event_engine_post()`: possible, but no waiting was
  seen on `lwq->lock`.
- A futex for the doorbell: see above.
- A read-write lock for the process table: a read lock also writes to the
  shared cache line.
- Weaker memory order for reference counts: no gain on x86-64. A small gain on
  arm64 is possible, not measured.

## How to keep this page true

- The property that a lock protects belongs in
  [freeunit-model](https://github.com/andypost/freeunit-model) if a model can
  break it. Its `formal/MANIFEST.md` binds a property to function names and a
  commit, and `formal/drift.py` lists the rows whose functions changed.
- The model does not cover the lock order, the memory order or the cost.
- Its page on shared memory calls `mmaps->mutex` a bottleneck at 32 to 64
  CPUs. That is not measured on the server. Here it waited in 1 % of the
  acquisitions with 4 CPUs.

Not written yet:

1. A script in `tools/perf` that repeats the measurements of this page.
2. A check that each lock call in `src/` is in the appendix.
3. A run of ThreadSanitizer that looks for lock order inversions under load.

## Appendix: functions that take each lock

Generated from `6c39190c`: 121 calls. The number is the count of calls if it
is more than one.

- `access_log->lock`:
  `nxt_router_access_log_count_lost`, `nxt_router_access_log_mark_lost` (2),
  `nxt_router_status_handler`
- `access_log->mutex`:
  `nxt_router_access_log_record`, `nxt_router_access_log_reopen_ready`
- `app->mutex`:
  `nxt_request_rpc_data_unlink`, `nxt_router_adjust_idle_timer` (2),
  `nxt_router_app_abandon`, `nxt_router_app_abandoned_settle`,
  `nxt_router_app_get_port_for_quit`, `nxt_router_app_normal_quit`,
  `nxt_router_app_port_close`, `nxt_router_app_port_error` (2),
  `nxt_router_app_port_get`, `nxt_router_app_port_ready`,
  `nxt_router_app_port_release` (2), `nxt_router_app_port_replace`,
  `nxt_router_app_requeue_handler`, `nxt_router_app_resend` (3),
  `nxt_router_app_resend_post`, `nxt_router_app_restart_handler`,
  `nxt_router_app_start_failed` (2), `nxt_router_app_unaccounted_release`,
  `nxt_router_detached_apply`, `nxt_router_free_app`,
  `nxt_router_new_port_handler`, `nxt_router_req_headers_ack_handler`,
  `nxt_router_response_ready_handler`, `nxt_router_start_app_process`,
  `nxt_router_start_app_process_handler`
- `ctx_impl->mutex` (libunit):
  `nxt_unit_ctx_free_rbufs`, `nxt_unit_ctx_unpark_req`,
  `nxt_unit_mmap_buf_get`, `nxt_unit_mmap_buf_release`,
  `nxt_unit_process_awaiting_req`, `nxt_unit_process_pending_rbuf`,
  `nxt_unit_process_read_msg` (2), `nxt_unit_process_ready_req`,
  `nxt_unit_quit`, `nxt_unit_read_buf_get`, `nxt_unit_read_buf_release`,
  `nxt_unit_request_hash_add`, `nxt_unit_request_hash_find`,
  `nxt_unit_request_info_get` (2), `nxt_unit_request_info_release`,
  `nxt_unit_test_wait_shm_ack`, `nxt_unit_unpark_rbufs`,
  `nxt_unit_wait_shm_ack`, `nxt_unit_websocket_frame_get`,
  `nxt_unit_websocket_frame_release`
- `lib->incoming.mutex`:
  `nxt_unit_ctx_free_rbufs`, `nxt_unit_incoming_mmap`,
  `nxt_unit_test_parked_rbufs`
- `lib->mutex` (libunit):
  `nxt_unit_add_port` (3), `nxt_unit_create_port`, `nxt_unit_ctx_free`,
  `nxt_unit_ctx_init`, `nxt_unit_ctx_unpark_req`, `nxt_unit_lib_release`,
  `nxt_unit_process_port_refused`, `nxt_unit_quit`, `nxt_unit_remove_pid`,
  `nxt_unit_remove_port`, `nxt_unit_req_headers_fail`,
  `nxt_unit_request_check_response_port`, `nxt_unit_response_port_ready`,
  `nxt_unit_test_port_awaited`
- `lib->outgoing.mutex`:
  `nxt_unit_mmap_get` (2), `nxt_unit_new_mmap`
- `lwq->lock`:
  `nxt_locked_work_queue_add`, `nxt_locked_work_queue_move`,
  `nxt_locked_work_queue_pop`, `nxt_thread_pool_init`
- `mmaps->mutex`:
  `nxt_port_mmap_get`, `nxt_router_send_mmap`
- `mmaps->mutex` (libunit: incoming or outgoing):
  `nxt_unit_check_rbuf_mmap`, `nxt_unit_mmap_read`
- `mod->lock`:
  `nxt_log_moderate_allow`, `nxt_log_moderate_timer_handler`
- `port->write_mutex`:
  `nxt_port_error_handler`, `nxt_port_msg_chk_insert`,
  `nxt_port_msg_fd_uncount`, `nxt_port_msg_first`, `nxt_port_msg_insert_tail`,
  `nxt_port_release_reserved_msgs`, `nxt_port_socket_cancel`,
  `nxt_port_write_msgs` (2)
- `process->incoming.mutex`:
  `nxt_port_get_port_incoming_mmap`, `nxt_port_incoming_port_mmap`,
  `nxt_router_oosm_handler`
- `router->lock`:
  `nxt_router_access_log_get` (2), `nxt_router_access_log_release`,
  `nxt_router_access_log_reopen_handler`, `nxt_router_access_log_use`,
  `nxt_router_conf_ready`, `nxt_router_conf_release` (2),
  `nxt_router_listen_socket_create`, `nxt_router_listen_socket_release`
- `rt->processes_mutex`:
  `nxt_port_release`, `nxt_process_broadcast_shm_ack`, `nxt_process_use`,
  `nxt_runtime_process_add`, `nxt_runtime_process_find`,
  `nxt_runtime_process_get`, `nxt_runtime_process_ref`,
  `nxt_runtime_process_remove`
