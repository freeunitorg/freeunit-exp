#!/usr/bin/env python3
"""loopvariant.py TREE : the same ring without the writer thread.  -DALOG_FLUSH=1: each engine writes its ring at the end of an
event loop iteration, under the mutex of the log.  -DALOG_FLUSH=2: by an engine timer of 10 ms, or when a quarter is full."""
import sys
T = sys.argv[1]
def edit(p, prs):
    s = open(T + '/' + p).read()
    for a, b in prs:
        assert s.count(a) == 1, (p, s.count(a), a); s = s.replace(a, b)
    open(T + '/' + p, 'w').write(s)
edit('src/nxt_access_log.h', [("    nxt_access_log_ring_t     *next;\n};", "    nxt_access_log_ring_t     *next;\n    nxt_timer_t               timer;\n    uint8_t                   posted;\n};")])
edit('src/nxt_access_log_writer.c', [
("/* The engine's side. */\n", """/* The engine's side. */

static void
nxt_access_log_flush_handler(nxt_task_t *task, void *obj, void *data)
{
    nxt_access_log_ring_t  *ring;

    ring = data;
    ring->posted = 0;

    nxt_thread_mutex_lock(&ring->log->mutex);
    (void) nxt_access_log_ring_drain(ring->log, ring);
    nxt_thread_mutex_unlock(&ring->log->mutex);

    nxt_router_access_log_release(task, &nxt_router->lock, ring->log);
}


static void
nxt_access_log_flush_timer(nxt_task_t *task, void *obj, void *data)
{
    nxt_timer_t  *timer;

    timer = obj;
    nxt_access_log_flush_handler(task, NULL, nxt_timer_data(timer, nxt_access_log_ring_t, timer));
}


static void
nxt_access_log_flush_post(nxt_access_log_ring_t *ring, size_t used)
{
    nxt_event_engine_t  *engine;

    engine = ring->engine;

    if (!ring->posted) {
        ring->posted = 1;
        nxt_router_access_log_use(&nxt_router->lock, ring->log);

#if (ALOG_FLUSH == 1)
        nxt_work_queue_add(&engine->close_work_queue, nxt_access_log_flush_handler, &engine->task, NULL, ring);
#else
        ring->timer.work_queue = &engine->close_work_queue;
        ring->timer.handler = nxt_access_log_flush_timer;
        ring->timer.task = &engine->task;
        ring->timer.log = engine->task.log;
        nxt_timer_add(engine, &ring->timer, 10);
#endif
    }

#if (ALOG_FLUSH == 2)
    if (used > ring->size / 4) {
        nxt_thread_mutex_lock(&ring->log->mutex);
        (void) nxt_access_log_ring_drain(ring->log, ring);
        nxt_thread_mutex_unlock(&ring->log->mutex);
    }
#endif
}

"""),
("    if (nxt_slow_path(!t->started && nxt_access_log_thread_start() != NXT_OK))\n    {\n        goto done;\n    }\n", "    (void) nxt_access_log_thread_start;\n"),
("    if (!log->writer) {\n        log->writer = 1;\n", "    if (0) {\n"),
("    if (nxt_slow_path(nxt_atomic_load(&nxt_access_log_thread.idle))) {\n        if", "    nxt_access_log_flush_post(ring, tail + size - ring->head_seen);\n    return;\n\n    if (nxt_slow_path(nxt_atomic_load(&nxt_access_log_thread.idle))) {\n        if"),
])
