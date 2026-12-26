# How other servers log 



- nginx: format compiled to literal and variable operations. buffer=size flush=time per process, no lock. A record larger than the buffer is written directly. ENOSPC: the log is skipped for the rest of that second. Lost records are not counted. access_log off in server, location; if=condition; several logs.
- HAProxy: a thread sends one datagram for each record, MSG_DONTWAIT, and counts dropped logs on EAGAIN. Ring buffers drop and write "N events dropped" into the stream. Per rule: http-request set-log-level silent. sample ranges per target. Typed JSON fields.
- Apache httpd: one write per record; BufferedLogs is one buffer per process with a mutex, no timer. env= and expr= conditions. %L links the access and the error log.
- Envoy: JSON compiled at load to raw pieces and typed providers. Workers append to a buffer under a short lock; one flush thread per file writes, by timer (10 s) or size (64 KB). Optional cap, above it records are dropped and counted (write_dropped). SIGUSR1 sets a flag that the flush thread handles. Filters: status, duration, random sampling, header, and/or. No per-route log.
- Go: zap, zerolog, slog format in the request thread with pooled buffers and take a mutex for the write; zerolog diode is a lossy ring that reports missed records. Caddy: log_skip per route, hash and IP mask filters. Traefik: buffered channel that blocks when full, filters by status, retries and minimum duration.
- Rust: tracing-appender has a bounded channel and a worker thread, lossy by default with a counter, batch until the channel is empty, bounded flush at exit.

Requirement added by the maintainer: the log must be switchable per route. FreeUnit has only one global "if" today.

The survey was written by a small model from the sources of each project. Two points were checked again: the scope of the Apache directives and `log_skip` of Caddy.

# History of the access log write

| Date | Change |
| --- | --- |
| 2003 | nginx: the first log code in the history, one `write()` for each request |
| 2005, 0.3.7 | nginx: `buffer=`; 0.3.8 fixed the lost buffer at a graceful exit |
| 2006, 0.3.38 | nginx: a full disk pauses the log for one second |
| 2012, 1.3.10 | nginx: `flush=` and `gzip=` |
| 2014, 1.7.0 and 1.7.1 | nginx: `if=`, syslog |
| 2015, 1.7.11 | nginx: thread pools, not for logs. No asynchronous log was found |
| 2018-04-11 | Unit: access log (204c3947), one write on the engine thread, no lock |
| 2022 | Unit: own file, `format` |
| 2024 | Unit: `if`, JSON |
| 2026-10-18 | FreeUnit: loss counter, repair of torn lines, and the mutex around the write (40aab57e, 1.37.1) |
| 2026 | nginx: protection against an overrun of the log buffer (4d32a270). Lesson: do not compute the length in a separate pass |
