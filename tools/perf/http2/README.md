# HTTP/2 and the HTTP/1 split: measurement kit

It answers two questions on real hardware:

1. Did HTTP/1 get slower when the protocols were split from the core?
2. What does HTTP/2 cost, with 16 streams and with one?

| Name | Commit of freeunitorg/freeunit | What |
|---|---|---|
| before | `93afde8f` | the commit of master under the branches |
| after | `569dfa92` | [PR 1200](https://github.com/freeunitorg/freeunit/pull/1200): HTTP/2 on top of the HTTP/1 and TLS splits (1175, 1163) |

HTTP/2 uses the nghttp2 library. Nothing here is a release.

## Results of 2026-12-24

Two runs on each machine, 8 rounds of 5 s: an x86-64 machine with hardware
counters, and an ARM virtual machine with two CPUs, Alpine and no counters.
The reports and all the rows are in [measured/](measured/). Run 1 used the
first version of the kit (`57ad77a9`) with the same two commits; its JSON does
not name them. The table is the
router's CPU time per request in run 2.

| Question | x86-64 | ARM |
|---|---|---|
| HTTP/1 without TLS, after against before | no difference above the noise | no difference above the noise |
| HTTP/1 over TLS, empty response | +1.3 % (noise +0.7 %), instructions +0.5 % | **+10.5 %** (run 1: +11.4 %) |
| HTTP/1 over TLS, 612 bytes | +0.2 % (noise +1.7 %) | **+4.9 %** (run 1: +5.1 %) |
| HTTP/1 over TLS, 100 KB | +0.5 % (noise +0.5 %) | -0.5 % (noise -1.2 %) |
| HTTP/2 against HTTP/1.1 over TLS, 16 streams: empty / 612 bytes / 100 KB | -80.9 % / -56.1 % / +12.4 % | -46.3 % / -41.2 % / +44.8 % |
| The same with one stream | +8.7 % / +16.3 % / +20.6 % | +22.3 % / +24.5 % / +66.3 % |

### What makes HTTP/1 over TLS slower on ARM

`run.sh tls` ran once on each machine (`arm-tls`, `x86-64-tls` in
[measured/](measured/)). CPU time per request on ARM against "before":

| Build | empty | 612 bytes |
|---|---|---|
| before2, the same program: the noise | +0.6 % | +0.4 % |
| before-turned, another link order | +1.0 % | +1.1 % |
| after-without-h2, the split without `--h2` | -1.7 % | -1.8 % |
| after-off, built with `--h2`, `"http2"` off | **+9.8 %** | **+5.2 %** |
| after, `"http2"` on | **+11.0 %** | **+5.1 %** |
| after-turned | **+7.5 %** | **+4.4 %** |

So the split costs nothing and the link order is not the cause. The time comes
with `--h2` at build time, also when no listener uses HTTP/2. On x86-64 no
build differs above the noise.

`run.sh link` (`arm-link`, 8 rounds, `"http2"` off everywhere) names the part of
the build. Against `plain`, a build without `--h2`:

| Build | empty | 612 bytes |
|---|---|---|
| plain2, the same program: the noise | +0.7 % | -1.6 % |
| plain-library, only linked with nghttp2 | **+16.2 %** | **+5.0 %** |
| h2 (`--h2`) | **+15.6 %** | **+4.8 %** |
| h2-stubs, our HTTP/2 code without the library | +0.8 % | -0.4 % |
| h2-module (`--h2-module`), library loaded later | +1.4 % | -0.2 % |

**Our code costs HTTP/1 nothing. Linking `unitd` with `libnghttp2.so` does**,
although nothing calls the library: a build without any HTTP/2 code is just as
slow with it.

Advice for a build on Alpine/ARM: `--h2-module` and `./configure http2`, not
`--h2`. The module was measured only with `"http2"` off and only on ARM. On x86-64
with glibc `--h2` costs nothing, so there is no reason to avoid it there.

Why the library matters is not proven, but the memory allocator of musl is the
main suspect. A second run on ARM (`arm-link-faults`, 4 rounds) counted page
faults of the router per request:

| Build | faults, empty | CPU, empty | faults, 612 bytes | CPU, 612 bytes |
|---|---|---|---|---|
| plain | 0.118 | | 0.459 | |
| plain2 | 0.117 | -0.8 % | 0.459 | +0.6 % |
| h2-stubs | 0.118 | +2.1 % | 0.458 | +0.5 % |
| h2-module | 0.117 | +2.4 % | 0.461 | +2.4 % (+1.0..+5.9) |
| plain-library | **0.321** | **+15.3 %** | **0.576** | **+5.8 %** |
| h2 | **0.323** | **+16.4 %** | **0.576** | **+7.2 %** |

Only the two slow builds have more page faults. `strace` on Alpine x86-64 in a
cloud container shows where such faults can come from: the router gives small
groups of memory back to the kernel and takes them again, 0.05 to 0.38 pairs of
`mmap` and `munmap` per request, also without the library (counted by hand, the
kit has no script for it). How often may depend
on the state of the heap, which a library loaded at start changes.

This is a correlation, not a proof. The `mmap` calls were not counted on ARM, and
the container did not show the slowdown clearly. With 612 bytes there are fewer
extra faults than with an empty response (0.12 against 0.20) for a similar extra
time, so they may not be the whole cost. The module had no more faults than
`plain`; its +2.4 % for 612 bytes was -0.2 % in the first run. Huge pages are not
the reason: `plain-library` has the same ones as `plain` (`AnonHugePages` in the
`smaps` files that `run.sh link` writes; those files are not committed).

Left for later: the same builds with another allocator. If the difference goes
away, the allocator is the reason, and a plain build on Alpine may gain too.

### Big responses over HTTP/2

A full DATA frame took two TLS records, the second one for nine bytes, so 14
`write()` calls for 100 KB instead of 8. The commit `68193ffa` of PR 1200 fixes
it. The first table is from before the fix. With it, 100 KB costs:

| | x86-64 | ARM |
|---|---|---|
| against HTTP/2 without the fix, 16 streams / 1 stream | -21.2 % / -21.2 % | -11.7 % / -14.1 % |
| against HTTP/1.1 over TLS, 16 streams / 1 stream | -8.9 % / -4.2 % | +25.8 % / +40.4 % |

These cells had no second run of the same build, so they have no noise figure.
The kit measures it now. ARM is still dearer; the reason is not known.

## Run

```sh
./run.sh check    # what is missing; changes nothing
./run.sh          # check, build, measure, clean up; about 30 minutes
./run.sh tls      # HTTP/1 over TLS and the big HTTP/2 responses; as long
./run.sh link     # what in a --h2 build slows HTTP/1 over TLS down; 20 minutes
./run.sh clean    # only clean up, for example after a power cut
```

The machine needs two cores and must do nothing else. The kit works without
root; with root it also fixes the CPU frequency for the run. The settings are
at the top of `run.sh`.

## What it leaves

Two small files in `results-*/`: `report.md` and `rows.json`. The builds
(about 100 MB, 300 MB for the other modes) are in `work/`, which is removed at the end, also after a
failure or Ctrl-C. The clean-up stops only its own processes, sets the CPU
frequency back, and prints what is left and the free disk space.

It installs no packages. `run.sh check` names the missing ones, and how to
remove them again.

It takes the lock `/tmp/fu-bench.lock` and does not start when somebody else
has it.

## How it measures

- The server runs on one CPU, `h2load` on other cores.
- Every round starts each build anew, in turning order. "before2" is the same
  program as "before", and "after2" as "after" (HTTP/2 only), so their
  difference is the noise. A change that is not larger than the noise is not a
  result.
- CPU time, instructions and cycles are those of the router process, divided
  by the finished requests. A machine without hardware counters reports only
  the time.
- The limit of 1000 requests per HTTP/2 connection is raised in the "after"
  build, because `h2load` does not open a new connection. HTTP/1 does not read
  this limit.
- `report.md` and `rows.json` name the two commits and the raised limit.
- HTTP/2 is linked into `unitd` here. The loadable modules are not measured.

## run.sh tls

It asks if the split makes HTTP/1 over TLS slower, or only the place of the
code in memory. Against "before" it measures:

- `before-turned` and `after-turned`: the same objects, linked in the opposite
  order;
- `after-without-h2`: the new code, built without `--h2`;
- `after-off`: the "after" build with `"http2"` off in the listener.

If `before-turned` moves as far from "before" as "after" does, the place of the
code explains the difference. If all the "after" builds are slower and
`before-turned` is not, the split is the cause.

It also measures 100 KB over HTTP/2 with the fix ("after") and without it
("old").

## run.sh link

All builds have the same source, and `"http2"` is off in every listener:

- `plain`: without `--h2`; `plain2` is the same program;
- `plain-library`: `plain`, but `unitd` also loads `libnghttp2.so`;
- `h2-stubs`: `--h2`, but with functions that only abort in place of the
  library (nothing calls them here);
- `h2-module`: `--h2-module`, the router loads HTTP/2 and the library at start;
- `h2`: `--h2`.

If `plain-library` is as slow as `h2`, the loaded library is the cause. If
`h2-stubs` is, it is our code or data. The run also writes `smaps-*.txt`, the
memory map of the router in every build, with the sizes of the pages.

## Tested

On x86-64 Linux in a cloud container without hardware counters: a full short
run of all three modes, a stop in the middle, `kill -9` and then `clean`, a failed
build, and a lock that somebody else has. The main mode ran twice on ARM and
twice on x86-64 with hardware counters. `run.sh tls` ran once on
both, `run.sh link` twice on ARM.
