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
4. The engine needs three things: a timer without bias, a clock finer than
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
0.4 ms to the median of its HTTP/1 neighbours on the engine. More router threads
give a similar relief without the hop, but that was not measured.

## Where the engine did not fit

File and line are of FreeUnit `f4c3d9d`.

1. The default timer bias of 50 ms (`src/nxt_timer.h`, `NXT_TIMER_DEFAULT_BIAS`)
   breaks loss timers. `nxt_timer_add()` also keeps the old time when the change
   is within the bias.
2. `src/nxt_time.c:117` reads `CLOCK_MONOTONIC_COARSE`, 4 ms steps on this kernel.
   A 5 ms timer on an idle engine was 2.4 ms late on average, 0.13 ms in the
   private loop (one run each). Under load and with loss it made no visible difference.
3. `nxt_timer_add()` counts from the time of the last poll, so the timeout must be
   corrected for the work done since.
4. The engine polls only when its queues are empty. A handler that queues itself
   again keeps other events waiting, so the UDP handler needs a budget.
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

Real network cards, more than one router thread, connection migration between
threads, 0-RTT, request bodies, real applications behind HTTP/3, browsers, ARM.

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
python3 tools/report.py                      # the tables of this page
```

The patch adds `src/nxt_h3lab.c` to the router; environment variables
`NXT_H3LAB_*` control it, and without them it does nothing. A plain `gcc` build
needs the variables that `build-unit.sh` sets.
