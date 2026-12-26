# Logging: design and plan

Status: draft for 1.38. Code base: master `6c39190c`, 2026-12-26. Numbers in
brackets [like this] wait for the measurement of the prototypes.

## Why

The router writes one access log record with one `write()` for each request, on
the thread of the event engine, under a mutex that all engines share.

- It costs 12 % of the requests/s of static responses with 1 thread and about
  29 % with 4 threads (`docs/synchronization.md`).
- A slow disk blocks the engine in `write()`. The other engines then wait for
  the mutex. `O_NONBLOCK` has no effect on a regular file. (Read, not tested.)
- A pipe that nobody reads does not block: the log is opened with
  `O_NONBLOCK`. There is no buffer, so each record above the size of the pipe
  is lost at once and counted. (Tested with a FIFO and `/dev/stdout`.)
- A full disk or a closed pipe: the write fails at once, the record is counted
  as lost, and the request goes on.

So a file can hold up the router, and a pipe loses records in each burst. A
buffer and a writer thread solve both.

## Decided

1. Writing is asynchronous and buffered by default.
2. A full buffer drops records and counts them. Requests do not wait. A setting
   selects waiting, for audit logs.
3. `"access_log": false` in a route action switches the log off for the route.
4. The structured format is JSON with the names of the OpenTelemetry semantic
   conventions. The text format stays, and stays the default.

## What we may change freely

The access log is inside the router. It uses no libunit call and no message to
an application, so nothing outside the server depends on its code. The outside
contract is small:

| Contract | Who depends on it |
| --- | --- |
| the default text format, byte for byte | log parsers of users |
| `access_log` as a string or an object with `path`, `format`, `if` | configurations |
| the reopen at SIGUSR1 | logrotate |
| `access_log.lost` in `/status` | monitoring |
| `nxt_unit_log()`, `nxt_unit_req_log()`, `log_fd` | modules and programs that use libunit |

## The log paths today

| Path | Written by | Destination | Plan |
| --- | --- | --- | --- |
| access log | router engines | file | new writer, this page |
| error log | each process, `nxt_log_time_handler()` | stderr | stays synchronous: the last line before a crash is the important one. JSON as an option later |
| libunit log | application process, `nxt_unit_log()` | `log_fd` | same as the error log, the API does not change |
| output of an application | the application | `stdout`, `stderr` files or the error log | not changed |

## Design

```text
request end -> filter -> record -> batch of the engine -> writer thread -> sink
               (route,   (compiled  (no lock, no         (one per log)    (file,
                if,       format)    system call)                          pipe,
                sample)                                                    ...)
```

### 1. Filter

The cheapest record is the one that is not built. The order is: the flag of the
route, then `if`, then sampling. A request that is switched off must cost one
test of a flag.

### 2. Record

The format is compiled when the configuration is applied: fixed bytes (keys,
quotes, commas) and value writers. A request only appends values.

- Each value writer has a type: string, integer, time, duration.
- A value that is absent leaves out its key.
- The log has its own JSON escape function. It copies runs of plain bytes and
  escapes the rest. Invalid UTF-8 is replaced, never written.
- No allocation for a field. No `nxt_conf_value_t`.
- A record has a maximum size (#792). A field that does not fit is cut and
  marked. The record stays valid JSON.

### 3. Batch

Each engine has its own buffers for each log. Only this engine writes to them,
so there is no lock. A record is never split between two buffers.

- If the writer is idle at the end of an event loop iteration, the engine hands
  the buffer over at once. With little traffic a record appears immediately.
- If the writer is busy, the engine keeps filling the buffer. So the batch grows
  with the load, and no timer value has to be tuned.
- Limits: [64 KB] for a buffer, [1 MB] for each engine and log.

### 4. Writer

One thread for each open log. A log that blocks does not stop another log. The
writer owns the descriptor. Only the writer writes, repairs a torn line, writes
the loss marker and replaces the descriptor at a reopen.

`nxt_router_access_log_record()`, `access_log->mutex` and `access_log->lock` go
away.

### 5. Sink

The interface of #954 carries one record for each call. It must carry a batch,
or each sink pays one system call per record again:

```c
typedef struct {
    struct iovec  *iov;      /* whole records only */
    nxt_uint_t    niov;
    nxt_uint_t    records;
    size_t        size;
} nxt_log_batch_t;

/* Bytes accepted. A short count carries errno. May block: only the writer
   thread calls it. */
ssize_t  (*write)(void *sink, const nxt_log_batch_t *batch);
```

The caller finds the first record that is not written whole from the count of
bytes, so it repairs the line and counts the loss as today. A datagram sink
such as syslog also needs the limits of single records, so the batch must give
them. Open: an array of lengths, or a scan for the newline.

## Behaviour that must be defined

| Event | Behaviour |
| --- | --- |
| full buffer, default | the new record is dropped and counted |
| full buffer, waiting | the engine waits for the writer. All its connections wait too. Document it |
| slow or stopped reader | records are dropped after the buffer is full. Requests go on |
| full disk, closed pipe | the write fails, all records of the batch that are not whole are counted. Try again after a pause, not at each batch |
| full pipe | the writer waits with `poll()`: the descriptor is not blocking. The engines go on |
| partial write | the writer finishes it. If it cannot, the next write starts with a newline |
| after a loss | a marker says how many records are missing, as today. In JSON the marker is a JSON object |
| SIGUSR1 | the writer writes what it has to the old file, then changes the descriptor. The main engine does not wait |
| new configuration without the log | the last user releases the log, the writer writes the rest and ends |
| graceful quit | the writer gets [1 s] to write the rest. What is left is counted and reported in the error log |
| SIGKILL, crash | the buffers are lost: up to the limit of each engine. Today at most one record of each engine is lost |
| order | the records of one engine are in order. Records of two engines can be out of order by one batch. Sort by the time field |

Always true: requests that pass the filter = written + dropped.

## Configuration, a sketch

```json
{
    "access_log": {
        "path": "/var/log/unit/access.log",
        "format": "json",
        "if": "$status",
        "buffer": { "size": 1048576, "full": "drop" }
    },
    "routes": [
        { "match": { "uri": "/health" },
          "action": { "return": 200, "access_log": false } }
    ]
}
```

- `buffer.full` is `drop` (default) or `wait`.
- `"buffer": false` gives today's synchronous write. It is the way back if the
  new writer has a defect. Remove it one release later.
- `access_log: false` in an action wins over an earlier action of the same
  request. The last action that sets it decides.

## The open pull requests

| Pull request | What stays | What changes |
| --- | --- | --- |
| #196, `"format": "json"` | the names, the types, the redaction of signatures | the record is built by the compiled format, not with configuration values |
| #954, sink interface | the table, the version, the file sink | `write` takes a batch. Do this before the merge: later it is a new version |
| #792, record bound | the limit | becomes part of the record builder, with the fields cut |
| #778, credentials | the rule | becomes an attribute of a value writer, decided when the format is compiled |

## Order of work

| Step | Content | Size | Needs |
| --- | --- | --- | --- |
| L0 | measurement script and tests: slow reader, full disk, reopen under load, quit, count of records | S | - |
| L1 | `"access_log": false` in an action | S | - |
| L2 | batches in the sink interface (#954) | S | - |
| L3 | engine buffers and the writer thread, text format unchanged | L | L0, L2 |
| L4 | compiled formats, own escape function, record bound (#792) | M | L0 |
| L5 | `"format": "json"` (#196) and credential rules (#778) | M | L4 |
| L6 | counters in `/status` and in the metrics (#1167): written, dropped by reason, bytes in the buffer | S | L3 |
| L7 | JSON for the error log and libunit, one request id in all logs | M | L5 |
| L8 | sampling, more sinks (syslog, socket) | M | L3, L5 |

L1 to L4 do not depend on the names in the JSON, so they can start now. L3 and
L4 can be done in parallel: L3 moves bytes, L4 makes them.

All steps are for 1.38 or later. Nothing goes to 1.37.4: a new thread and a new
default are not a patch release change.

## When is it good enough

- An A/A run gives the noise. A difference smaller than that is no result.
- `"access_log": false` costs nothing that can be measured.
- With a stopped reader the requests/s stay within the noise of a run with a
  fast reader. This holds today for a pipe and must stay true.
- A reader that is late by less than the buffer loses nothing.
- The default text format is byte for byte the same.
- written + dropped = requests that pass the filter, in each test.
- ThreadSanitizer and AddressSanitizer are clean under reopen and
  reconfiguration.

## Model

New rows for `freeunit-model`: written + dropped = accepted; no torn record
stays without a repair; a record that was taken before a reopen is not written
to a file that is closed; the quit ends when the sink blocks for ever.

## Open decisions

1. The limits: 1 MB for each engine and log, 1 s at the quit.
2. JSON marker of a loss: a record with an own `event.name`, or a comment line.
3. A version of the JSON schema in each record, or only in the documentation.
4. Personal data: client address and query are in the record. Off, masked or
   on by default?
5. Does the default format become JSON in a later major release?
