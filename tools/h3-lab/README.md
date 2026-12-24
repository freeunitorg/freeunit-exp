# HTTP/3 lab

Prototypes and measurements for one question: **does HTTP/3 need its own event
loop in FreeUnit, and which QUIC library should it use?** Nothing here is a
feature, and nothing here goes into a release.

## Answers

1. **HTTP/3 does not need its own loop.** ngtcp2 runs inside the event engine of
   the router, on one UDP descriptor and one `nxt_timer_t`. It costs the same CPU
   there as in a private loop, within the noise. A thread of its own costs
   1.5 times the CPU for a small answer, because each request goes to the engine
   and back.
2. **ngtcp2 with OpenSSL 3.5 or later for TLS is the best fit of the C variants.**
   The QUIC server inside OpenSSL costs about twice the CPU and twice the memory
   per connection.
3. **The WASM sandbox costs 1.2 to 2.2 times the CPU** of the same Rust code, if the
   host does the encryption. With encryption inside the sandbox, a 1 MB file costs
   8 times more.
4. **Several router threads work with one UDP socket for each** (`SO_REUSEPORT`), if
   the connection ID names the thread and a small BPF program reads it. With the
   hash of the kernel alone, connections hang when a client's address changes, and
   also when `listen_threads` grows. Two threads give about twice the requests.
   When `listen_threads` goes down, the leaving engine sends GOAWAY, finishes its
   requests and hands new clients over, so nothing is lost. The program needs no privileges and
   works in a default Docker container; where it does not, the threads pass datagrams
   on to each other and the log says so.
5. **A PHP application answers over HTTP/3** through the ordinary routes, on top of the
   HTTP/2 module of freeunit#1200. For PHP answers the router needs about the same CPU as
   with HTTP/2. Request bodies cost 1.5 times and 1 MB files 1.6 times as much (see
   "Applications").
6. The engine needs three things: a timer without bias, a clock finer than
   `CLOCK_MONOTONIC_COARSE`, and a limit on work per event (see
   "Where the engine did not fit").

## Variants

| Name | QUIC | TLS and encryption |
|---|---|---|
| `ngtcp2-ossl35`, `-ossl41`, `-awslc` | ngtcp2 1.27.0 | OpenSSL 3.5.10, OpenSSL 4.1.1, AWS-LC 5.19.0 |
| `ossl35`, `ossl41` | OpenSSL itself | the same OpenSSL |
| `rust` | quinn-proto 0.11.19 | AWS-LC through rustls |
| `wasm-hostcrypto` | quinn-proto in Wasmtime 48.0.12 | on the host |
| `wasm-softcrypto` | quinn-proto in Wasmtime 48.0.12 | in the guest, pure Rust |

`wasm-softcrypto` is measured but no longer built. Its only TLS provider,
`rustls-rustcrypto` 0.0.2-alpha, pins `rsa`, `curve25519-dalek`, `crypto-bigint` and
`rustls-webpki` 0.102 with open security advisories (RUSTSEC-2023-0071, -2026-0387,
-2026-0620, -2026-0382 and four more). The pre-release 0.1.0-pre.0
was not tried: it is another variant than the measured one. To build it for a measurement only, apply
`patches/wasm-softcrypto.patch` and drop `--locked` in `wasm/build.sh`.

The C variants use nghttp3 1.20.0. All variants implement `lab/lab.h` and send
the same answers. The answer is a block of memory, so there is no routing, no
file and no application: these numbers are a lower bound of the real cost.

## Conditions

One virtual machine, 4 cores, Xeon 2.1 GHz, kernel 6.18, loopback. The server
has one core, the client (`h2load`) two others. Medians of 3 runs of 3 seconds.
**One variant differs by up to 65 % from run to run.** The answers above use only
differences where the ranges of the runs do not overlap; the one weak case is Rust
against WASM at 1 MB, where they touch. A real network card was not used.

The raw records are in `results/`, `results/info.json` names the exact sources, and
`tools/report.py` computes every table with the range of the runs. The rows of
`unitd` carry a warning that the server may run on the client's cores: it is the
main thread of the router, which is not pinned and used no CPU time. These rows are
in the medians.

## Libraries (standalone server)

CPU microseconds per request; in brackets, requests per second on one core.

| Variant | 100 B | 10 KB | 1 MB | new connection | KB per idle connection |
|---|---|---|---|---|---|
| ngtcp2, OpenSSL 3.5 | 3.7 (265k) | 16 (62k) | 1203 (829) | 540 | 70 |
| ngtcp2, OpenSSL 4.1 | 4.3 (229k) | 14 (69k) | 1024 (971) | 390 | not measured |
| ngtcp2, AWS-LC | 3.4 (290k) | 13 (77k) | 996 (999) | 280 | 56 |
| OpenSSL QUIC 3.5 | 9.8 (102k) | 32 (31k) | 2380 (420) | 499 | 156 |
| OpenSSL QUIC 4.1 | 7.5 (133k) | 31 (33k) | 2442 (409) | 470 | 156 |
| Rust, native | 3.4 (291k) | 14 (73k) | 723 (1381) | 489 | 31 |
| Rust in WASM, host crypto | 5.5 (178k) | 17 (59k) | 1626 (613) | 790 | 19 |
| Rust in WASM, own crypto | 6.2 (160k) | 72 (14k) | 6046 (165) | not measured | not measured |

- OpenSSL QUIC has no list of ready connections. With the one listener that its
  documentation describes, each event walks all connections: one busy connection
  costs 67 us per request alone and 2904 us beside 1000 idle ones (one run).
  `lab_ossl.c` avoids this with one listener per client address; the table shows
  that better mode. ngtcp2: 30 and 41 us.
- UDP segmentation offload (GSO and GRO) halves the CPU for 1 MB: 0.99 ms against
  2.26 ms (2 runs). It changes nothing for 100 bytes. OpenSSL has no GSO; the lab
  adds it with a BIO of its own.
- For scale, static files over HTTP/1.1 with TLS from the same router, one run:
  15, 25 and 589 us. This is not a comparison: the router reads real files there.

## Event loop (ngtcp2, OpenSSL 3.5, inside `unitd`)

CPU microseconds per request, engine and QUIC thread together:

| Where QUIC runs | 100 B | 10 KB | 1 MB |
|---|---|---|---|
| router engine, timer bias 0 | 4.6 | 16 | 1015 |
| router engine, timer bias 4 ms | 4.3 | 13 | 1105 |
| own thread, no hop (answers in the thread) | 4.1 | 16 | 987 |
| own thread, same core, request goes to the engine | 6.8 | 19 | 1056 |
| own thread, second core, request goes to the engine | 7.1 | 27 | 1154 |

Behind a link of 20 ms round trip, 200 Mbit/s and 1 % loss, the engine is as good
as the private loop with nanosecond timers (one run): 50 clients with 10 KB files get
p50 29 and 28 ms, p99 76 and 74 ms.

### HTTP/1 on the same engine

Latency of one HTTP/1.1 client, microseconds, median of 3 runs:

| HTTP/3 load beside it | engine p50 | engine p99 | own thread and core p50 | own thread and core p99 |
|---|---|---|---|---|
| none | 183 | 365 | 168 | 296 |
| 1 MB files, half load | 261 | 864 | 156 | 337 |
| 1 MB files, full load | 429 | 1097 | 126 | 326 |
| 100 B, full load | 584 | 1513 | 97 | 531 |

This is the one real gain of a separate thread: a busy HTTP/3 core adds 0.1 to
0.5 ms to the median of its HTTP/1 neighbours on the engine. This table has only 4 to
8 HTTP/3 clients. With 16 to 64 the delay is 2 to 3 ms; see
"HTTP/1 beside many HTTP/3 clients" for that and for what helps.

## Several router threads (ngtcp2, OpenSSL 3.5, inside `unitd`)

Each router engine has a backend and a UDP socket of its own, all on one port.
Byte 0 of every connection ID that the server gives out is the number of the
engine. Three ways to bring a datagram to the engine that has its connection:

- **hash**: the kernel picks the socket by addresses and ports;
- **bpf**: a program of six instructions (`h3_steer()` in the patch) returns that
  byte, and the kernel falls back to the hash if there is no such socket. This is
  the normal case for the first packets, whose ID the client has chosen;
- **forward**: hash, but an engine that gets a datagram of another one passes it
  on with `nxt_event_engine_post()`, all of one read together.

64 clients, 50 requests per second each, for 5 seconds. "Answered" is the share of
the requests that such clients should get through; a stuck connection sends no more.
Medians of 3 runs:

| | client addresses change each second | | `listen_threads` goes from 1 to 2 | |
|---|---|---|---|---|
| | answered | at the wrong engine | answered | at the wrong engine |
| hash, foreign datagrams dropped | 75 % | 942 | 72 % | 406 |
| hash, forwarded | 100 % | 22142 | 100 % | 18430 |
| bpf, foreign datagrams dropped | 100 % | 0 | 100 % | 0 |

The first row flatters the hash: the address changes again after a second, and
half of the stuck connections come back by chance.

Full load, 64 clients (16 for 1 MB), one core for each engine. Requests per second;
in brackets, CPU microseconds per request. The numbers of one engine differ from the
table above, because the clients are more and send fewer requests at once.

| | 100 B | 10 KB | 1 MB |
|---|---|---|---|
| 1 engine | 125k (8.0) | 57k (17) | 1058 (937) |
| 2 engines, hash | 281k (6.6) | 103k (19) | 2050 (971) |
| 2 engines, bpf | 271k (7.0) | 121k (16) | 2144 (911) |
| 2 engines, every short-header datagram forwarded | 122k (12.4) | 66k (22) | 752 (1479) |

- The BPF program has no cost that these runs can show. For 100 B the client was
  at its limit with two engines.
- The last row sends every datagram to the wrong engine on purpose
  (`NXT_H3LAB_STEER=wrong`), so it is the worst case: two engines do the work of
  one. As a safety net for a few datagrams, forwarding is fine; as the way to route,
  it is not. With 1 MB files at full load it also had a p99 of 0.2 to 0.4 s. One engine
  was busy and got the acknowledgements of the other one, whose connections then
  measured a round trip of 11 ms instead of 0.2 to 0.5 ms (one run, no loss). At 320
  and 610 files per second p99 was 21 to 22 ms, against 13 to 15 ms with BPF (one run).
- The number in the ID must be the engine itself, not a value modulo the number of
  engines. Otherwise adding an engine moves the old connections.
- The number of the engine is readable in the ID. It says little with a few engines,
  but a release should encrypt it (the QUIC-LB draft describes how).

### Containers, and when BPF does not work

The program is classic BPF, attached with `setsockopt(SO_ATTACH_REUSEPORT_CBPF)`. That
needs no privileges, unlike eBPF, which goes through the `bpf()` system call.
`tools/bpfcheck.c` attaches such a program and counts where 100 datagrams
arrive (without the program about half are right):

| Where | classic BPF | eBPF |
|---|---|---|
| user 65534, no capabilities, `no_new_privs` | works, 100 of 100 | refused |
| Docker 29.10, default settings (root, default seccomp profile) | works, 100 of 100 | refused |
| Docker, user 65534, `--cap-drop ALL`, `no-new-privileges`, read-only | works, 100 of 100 | refused |

Kubernetes was not run. By default a pod has no seccomp filter; with `RuntimeDefault`
under containerd it gets a profile that, by its source, allows `setsockopt` with any
option and `bpf` only with `CAP_BPF` or `CAP_SYS_ADMIN`. So the classic program should
work there too. gVisor is different: by its source (`SetSockOptSocket()` in
`pkg/sentry/socket/netstack/netstack.go`) it accepts the option and ignores it.

So there are two failures, a refusal and silence, and the lab has one way out for both:
the hash of the kernel picks the engine, and an engine passes foreign datagrams on
(`NXT_H3LAB_FORWARD=1`, the default). `tools/nobpf.c` makes both failures with a seccomp
filter. The test with changing client addresses, medians of 3 runs:

| | answered | passed on, of all received |
|---|---|---|
| refused with `EPERM` | 100 % | 24577 of 58037 |
| accepted and ignored | 100 % | 24854 of 58605 |

The log of the router says it, once at the start and once for each engine:

```
[warn] h3lab: no steering by connection ID (1: Operation not permitted), datagrams of other router threads are passed on
[warn] h3lab: worker 0 got a datagram of worker 1, it is passed on
```

The second line is the only sign of the silent failure, so a server should keep it.

The price: nothing while the hash is right, that is for a client that keeps its address
while `listen_threads` stays the same. A connection that moved pays for each datagram it
sends until it ends. The worst case, every datagram passed on, is the last row of the
load table: 12.4 us instead of 7.0 for 100 B, 22 instead of 16 for 10 KB, 1479 instead of
911 for 1 MB, and a later answer when the other engine is busy.

### Fewer `listen_threads`

`NXT_H3LAB_DRAIN=wait`: the leaving engine keeps its thread and its socket until its
connections end. Its clients get GOAWAY (see below). The kernel still gives it new clients. It hands their first packets to
another engine, which answers with an ID of its own, so the next packets go there
directly. No change of the BPF program is needed. `close` ends the connections at once.

This table is from before GOAWAY. 64 old clients work for 5 seconds, the change comes after 1.5 seconds, then new
clients come one after another. Medians of 3 runs:

| | old clients answered | new clients served | the thread is gone |
|---|---|---|---|
| 2 to 1, close | 60 % | all | at once |
| 2 to 1, wait | 100 % | all, 16 datagrams handed over | after the last old client |
| 2 to 1 to 2, close | 66 % | all | at once |
| 2 to 1 to 2, wait | 100 % | all, 7 datagrams handed over | not before the engine after it |

`h2load` does not open a new connection when the server closes one, so "close" looks worse
than with a browser. With AddressSanitizer (`tools/workers.py asan`, rows in
`results/workers_asan.jsonl`) three series of changes, one of them 3, 1, 3, 2, 1, 4 and 1
threads, give no report. The first version of the patch leaked 1.9 KB for each engine
that left; that is fixed.

**GOAWAY.** The leaving engine says it in two steps (RFC 9114, 5.2). The first GOAWAY has
the largest stream ID: open no more requests here. The second one, two probe timeouts
later, has the real ID, and the server refuses requests after it. When all are answered,
the server closes the connection. What is left after `NXT_H3LAB_DRAIN_MS` (30 seconds by
default) is closed, and the log says how many.

`listen_threads` goes from 2 to 1 under load. "Lost" are requests that began and got no
full answer. The first clients follow GOAWAY and also come again after a close, as a
browser does (`H2LOAD_RECONNECT=1`). The downloads are 8 files of 10 MB over 200 Mbit/s.
Ranges of 3 runs:

| | 50 requests/s from each of 64 clients: lost | 16 clients load 1 MB: lost | 8 slow downloads: lost | the thread is gone after |
|---|---|---|---|---|
| close | 0 | 6 to 10 | 4 to 7 | 0.02 s |
| GOAWAY | 0 | 0 | 0 | 0.03 s; downloads 1.2 to 2.5 s |
| GOAWAY, limit 1 s | not run | not run | 3 to 7 | 0.97 s |

- Closing at once loses each answer that is under way. GOAWAY loses none, and with
  clients that follow it the thread is free as fast.
- A client that does not come again by itself stops, but the thread is free after 0.07 s,
  because the server closes the connection after the second GOAWAY.
- The clients come again just when the old socket closes, and a first packet that is still
  in it is lost; such a client waits for a second. The first version lost 4 to 218 of 9600
  requests in this way (6 runs, seen as requests that were not sent). Now the engine
  empties the socket right before it closes it: 3 to 63 of 9600, about what a new
  connection costs.

What is left:

- The kernel moves the last socket into the place of a closed one, so engines can leave
  only from the end. In the last row the old thread stays, idle, until the newer one
  goes. An eBPF program with a socket map has fixed places and would not need this;
  it was not tried.
- After a close by the time limit the server forgets the connection. If that one packet
  is lost, the client waits for its own timeout; a stateless reset would tell it.
- A handshake that is under way while the number of sockets changes can land on another
  engine and start again.

### HTTP/1 beside many HTTP/3 clients

Latency of one HTTP/1.1 client, microseconds, p50 / p99, while 16 HTTP/3 clients get 1 MB
files or 64 get 100 bytes. The last column has the HTTP/3 requests per second of the
full runs. Medians of 3 runs; the last three variants use two cores.

| | no HTTP/3 | 1 MB, full load | 100 B, 60k/s | 100 B, full load | HTTP/3 1 MB / 100 B |
|---|---|---|---|---|---|
| 1 engine | 176 / 290 | 2248 / 7763 | 610 / 6570 | 3077 / 7365 | 876 / 119k |
| 1 engine, short turns | 181 / 311 | 1113 / 2611 | 337 / 1129 | 697 / 1806 | 1052 / 104k |
| 1 engine and an own HTTP/3 thread | 175 / 325 | 123 / 512 | 95 / 784 | 98 / 1155 | 1014 / 74k |
| 2 engines | 182 / 353 | 703 / 1660 | 174 / 1567 | 642 / 2597 | 2139 / 301k |
| 2 engines, short turns | 173 / 322 | 473 / 1390 | 185 / 1462 | 444 / 1133 | 2063 / 233k |

- On one busy engine an HTTP/1 request waits for the work of all HTTP/3 clients, so the
  delay grows with their number.
- "Short turns" is one `recvmmsg()` per event and then a poll
  (`NXT_H3LAB_BUDGET=1 NXT_H3LAB_YIELD=poll`). It cuts the delay on one engine to a half
  or less. The price for 100 B may be about 10 %; the ranges of the runs just do not
  overlap.
- **With the same two cores, two engines give 2 to 4 times the HTTP/3 requests of a
  separate thread, and the separate thread gives HTTP/1 the lower latency.** At a load
  that is not full (60k/s), the medians are 0.17 and 0.10 ms.
- The probe asks every 2 ms. These are the times from the real send ("raw" in the
  records), because a slower answer makes a queue in the probe itself.

## Applications (ngtcp2, OpenSSL 3.5, on freeunit#1200)

The rows above answer from memory. Here a request goes the whole way: routes, PHP 8.3,
files, a proxy, the access log. `patches/unitd-h3app.patch` applies to `68193ffa`, the
head of the draft freeunit#1200, and joins the QUIC backend to the stream layer that
HTTP/2 uses (`src/nxt_http_stream.c`). The HTTP/3 port takes its configuration from the
TCP listener whose port is in `NXT_H3LAB_APP`.

What the join needed:

- `nxt_http_stream_open()` takes a `nxt_conn_t`, and QUIC has none for a client. It
  uses only the listener's configuration, both addresses and the TLS flag. The new
  `nxt_http_stream_create()` takes the configuration, and the caller sets the rest.
- The protocol hook `request_conn` must return a `nxt_conn_t` for proxied requests.
  Only its work queues are used, so the lab returns one empty connection per thread.
- nghttp3 drops a malformed `:authority` without an error. A request with neither
  `:authority` nor a valid `host` gets 400.
- An answer stays in memory until the client acknowledges it, at most 1 MB for each
  answer. Then PHP waits, as with HTTP/1.

`tools/app.py check` asks with curl 8.17: fields and cookies, bodies to PHP from 0 to
40 MB with and without a length, answers of 0 to 30 MB, an answer in parts, HEAD, 204,
403, 404, 413, 431, 503, files, a proxy, a wrong length, 30 answers at once, streams that
curl resets, 20 aborted and 4 killed clients, and `listen_threads` from 2 to 1 while PHP
answers. All pass, also with AddressSanitizer
(`results/app_check.txt`). LeakSanitizer reports only
the PHP processes at exit, not the router. 720 aborted requests in six rounds
left its private memory at 89 to 90 MB from the third round on.

When a client is killed in the middle of a large answer, the server learns of it only
by the idle timeout (60 s here, 3 s in the test), and one PHP process waits so long.
TCP usually reports a dead client sooner.

Load: the same `unitd` and configuration, router on one core, PHP (4 processes) on
another, h2load on two; 64 requests at a time (16 connections with 4 streams, or 64
connections with HTTP/1.1). Median of 3 runs, all over TLS:

| CPU us of the router per request | PHP, 6 B | PHP, 100 KB | PHP, body of 100 KB | file 100 B | file 1 MB |
|---|---|---|---|---|---|
| HTTP/3 | 19.8 | 456 | 307 | 18.9 | 1542 |
| HTTP/2 | 16.9 | 446 | 202 | 9.7 | 963 |
| HTTP/1.1 | 25.7 | 425 | 200 | 19.5 | 761 (2 runs) |

| Requests per second | PHP, 6 B | PHP, 100 KB | PHP, body of 100 KB | file 100 B | file 1 MB |
|---|---|---|---|---|---|
| HTTP/3 | 48,900 | 1,940 | 2,970 | 52,700 | 638 |
| HTTP/2 | 56,200 | 1,720 | 2,930 | 101,700 | 1,035 |
| HTTP/1.1 | 38,300 | 1,970 | 2,970 | 51,100 | 1,364 (2 runs) |

Runs differ by up to 50 %. #1200 closes a connection after 1,000 requests, and h2load does not come
back after that, so the lab patch lifts this limit; the HTTP/3 lab has none.

Two things seen on the way that are not about HTTP/3:

- HTTP/1.1, 64 connections, 1 MB files over TLS, router on one core: in some runs about
  half of the connections got no answer for 3 s while the others were served. This is why
  one run is left out. FreeUnit 1.37.3 does the same, so it does not come from HTTP/2 or
  from this lab. It is followed up apart from HTTP/3.
- A PHP process that waits for a slow client ignores SIGTERM, so `unitd` does not stop.
  Seen with plain HTTP/1.1 (`--limit-rate`, a 100 MB answer) and with HTTP/3.
  Not compared with `master`.

## Where the engine did not fit

File and line are of FreeUnit `f4c3d9d`.

1. The default timer bias of 50 ms (`src/nxt_timer.h`, `NXT_TIMER_DEFAULT_BIAS`)
   breaks loss timers. `nxt_timer_add()` also keeps the old time when the change
   is within the bias.
2. `src/nxt_time.c:117` reads `CLOCK_MONOTONIC_COARSE`, 4 ms steps on this kernel.
   A 5 ms timer on an idle engine was 2.4 ms late on average, 0.13 ms in the
   private loop (one run each). Under load and with loss it made no visible difference.
   `CLOCK_MONOTONIC` costs 38 ns a call instead of 7 (TSC clock source), once for
   each poll. HTTP/1.1 with 32 connections and a 100 B file: 101,000 to 117,000
   requests per second with the coarse clock, 114,000 to 123,000 with the fine one
   (4 runs each, in turns, FreeUnit `5790cf36`), so no loss is visible.
3. `nxt_timer_add()` counts from the time of the last poll, so the timeout must be
   corrected for the work done since.
4. The engine polls only when its queues are empty. A handler that queues itself
   again keeps other events waiting, so the UDP handler needs a budget. A small one: see
   "short turns" above.
5. `nxt_event_engine_post()` writes to an eventfd for each request. This is a
   large part of the price of the separate thread.

## Limits of the libraries

- **OpenSSL QUIC** (3.5 and 4.1; from its source, only the address change was
  tested): one congestion controller (NewReno), no pacing,
  packets stay at 1200 bytes, no 0-RTT on a server, no way to choose connection IDs
  and so no routing of a moved client to its thread. In the lab's mode with one
  listener per address, a client whose address changes hangs; with one listener,
  answers keep going to the old address. ngtcp2 and quinn-proto pass this test.
- **WASM**: a trap, a wild write or an exhausted memory in the guest leaves the
  process alive, but all connections of that instance die. An endless loop is
  stopped only with `LAB_EPOCH=1`, which cost 15 to 25 % more in a rough test. The
  host still reads UDP, and with host crypto it holds the keys and does TLS.

## Not measured

Real network cards, more than two busy router threads, 0-RTT, browsers, ARM, applications
other than PHP, WebSocket over HTTP/3.

## Run it

```sh
./get-sources.sh            # libraries, a test certificate, unit/ with the patch
./build-deps.sh > build-deps.log 2>&1        # the other scripts read this log
./build-h2load.sh           # the client; needs g++-14, libev-dev, libc-ares-dev
sh tools/build.sh
sh lab/build-ngtcp2.sh; sh lab/build-ossl.sh; sh wasm/build.sh
./check.sh lab-ngtcp2-ossl35 14210 0         # a short functional test
./build-unit.sh ngtcp2 ossl35
python3 tools/measure.py backends ngtcp2-ossl35,ossl41,rust 3
python3 tools/measure.py hosts ngtcp2-ossl35 3
python3 tools/measure.py neighbours 0
python3 tools/workers.py rebind 3             # also: nobpf, grow, shrink, again, leave, load, detour, h1
./app-setup.sh                               # PHP over HTTP/3: tree, curl, unitd
python3 tools/app.py check                   # also: asan, load 3
python3 tools/report.py                      # the tables of this page
```

`patches/unitd-h3lab.patch` adds `src/nxt_h3lab.c` to the router; environment variables
`NXT_H3LAB_*` control it, and without them it does nothing. A plain `gcc` build
needs the variables that `build-unit.sh` sets.
