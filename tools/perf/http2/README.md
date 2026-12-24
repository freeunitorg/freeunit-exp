# HTTP/2 and the HTTP/1 split: measurement kit

It answers two questions on real hardware:

1. Did HTTP/1 get slower when the protocols were split from the core?
2. What does HTTP/2 cost, with 16 streams and with one?

| Name | Commit of freeunitorg/freeunit | What |
|---|---|---|
| before | `93afde8f` | the commit of master under the branches |
| after | `569dfa92` | [PR 1200](https://github.com/freeunitorg/freeunit/pull/1200): HTTP/2 on top of the HTTP/1 and TLS splits (1175, 1163) |

HTTP/2 uses the nghttp2 library. Nothing here is a release.

## Run

```sh
./run.sh check    # what is missing; changes nothing
./run.sh          # check, build, measure, clean up; about 30 minutes
./run.sh clean    # only clean up, for example after a power cut
```

The machine needs two cores and must do nothing else. The kit works without
root; with root it also fixes the CPU frequency for the run. The settings are
at the top of `run.sh`.

## What it leaves

Two small files in `results-*/`: `report.md` and `rows.json`. The builds
(about 100 MB) are in `work/`, which is removed at the end, also after a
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

## Tested

On x86-64 Linux in a cloud container without hardware counters: a full short
run, a stop in the middle, `kill -9` and then `clean`, a failed build, and a
lock that somebody else has. The first real runs on ARM and on a machine with
hardware counters are still to come.
