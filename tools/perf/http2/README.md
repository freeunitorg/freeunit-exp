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

Open: **HTTP/1 over TLS is slower on ARM by about 1.3 us per request**, in
both runs. The cause is not known. On x86-64 the instructions per request are
nearly the same, and so are the system calls (counted once with `strace` in a
cloud container, not by this kit), so the place of the code
in memory is one guess. In the same run one program differed from itself by
6.2 % (HTTP/2, 16 streams, empty). `run.sh tls` is made to settle it.

Found: **big responses over HTTP/2 took two TLS records per DATA frame**, the
second one for nine bytes, so 14 `write()` calls for 100 KB instead of 8. The
commit `68193ffa` of PR 1200 fixes it. The numbers above are from before the
fix. In a cloud container (median of 7 rounds, noisy) it took 148 us down to
116 us with one stream, and 123 us down to 105 us with 16; HTTP/1.1 took 81 us
there. `run.sh tls` measures
this too.

## Run

```sh
./run.sh check    # what is missing; changes nothing
./run.sh          # check, build, measure, clean up; about 30 minutes
./run.sh tls      # HTTP/1 over TLS and the big HTTP/2 responses; as long
./run.sh clean    # only clean up, for example after a power cut
```

The machine needs two cores and must do nothing else. The kit works without
root; with root it also fixes the CPU frequency for the run. The settings are
at the top of `run.sh`.

## What it leaves

Two small files in `results-*/`: `report.md` and `rows.json`. The builds
(about 100 MB, 300 MB for `tls`) are in `work/`, which is removed at the end, also after a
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

## Tested

On x86-64 Linux in a cloud container without hardware counters: a full short
run of both modes, a stop in the middle, `kill -9` and then `clean`, a failed
build, and a lock that somebody else has. The main mode ran twice on ARM and
twice on x86-64 with hardware counters. `run.sh tls` has not run on real
hardware yet.
