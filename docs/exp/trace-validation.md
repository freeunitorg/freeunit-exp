# Trace validation: check the router against the model

Date: 2026-12-25. Refs #166, #191. Code: [tools/trace-check](../../tools/trace-check/README.md).

## Question

The TLA+ models describe the router. Nothing shows that the C code does what
they describe. Can a log of a running `unitd` be checked against a model, and
which tool is the best for it?

## Answer

Yes. A patch with 40 lines of log points and one small header is enough for
the application queue.
TLC accepts the logs of the real server and rejects the logs of three broken
builds. Stay with TLA+ and TLC for this. The new part is the method, not the
language.

## What was run

Server: FreeUnit `f4c3d9de9` (the C revision of the model), with
`formal-trace.patch`. Application: `unit_app_test`. x86_64, gcc 13.3, 4 cores.
TLC from `tla2tools.jar` v1.8.0. Model: `FreeUnitRoundTrip.tla` of
freeunit-model at `d5333de`. All requests answered 200.

| Log | Events | Processes | TLC result |
|---|---|---|---|
| 3 requests, one at a time | 46 to 48 | 1 | accepted, 1 to 2 s |
| 12 requests, 4 at once | 145 | 1 | accepted, 51 s |
| 6 requests, 2 at once | 87 | 2 | accepted, 2 s |
| 20 requests, 8 at once, 7 runs | 279 to 303 | 2 | accepted, 5 to 8 s each |
| `free-before-claim` build | 46 | 1 | rejected at event 7, `W_Free` |
| `no-flag-clear` build | 43 | 1 | rejected at event 13, `W_Dequeue` |
| `always-ring` build, 3 requests | 46 | 1 | accepted: the change has no effect without load |
| `always-ring` build, 30 requests, 16 at once, 3 runs | 417 to 433 | 1 | rejected at `R_Ring`, 3 of 3 |

The same patch on master `65c54c87` (after #1232 and #1241) gives logs that
the model of `f4c3d9de9` also accepts, with 1 and 2 processes. This says
nothing about the changes of those commits in the parts that have no log point.

With the flag off, the code of `nxt_router.o` and `nxt_port_socket.o` is the
same as without the patch. In `nxt_unit.o` 80 instructions differ, all of them
`mov $N,%edx` with a source line number.

## How it works

- Each log point is one step on shared memory or a socket. It writes the
  `CLOCK_MONOTONIC` time before and after the step, the pid and the result.
- Two events have an order only when their time intervals do not overlap.
  TLC tries the possible orders of the others. Specula and OmniLink use the
  same idea.
- Each event enables the model action of the same name and constrains its
  result. A step with no log point stays free.
- The log is accepted when TLC can take all its events. The check is written
  as an invariant that must be violated.

## One thing the model did not have

`poll()` in `nxt_unit_read_buf()` times out after 1000 ms and reads the queue
again. The model leaves this step out, and says so. A log of an idle server
has it, so the trace specification adds the step `W_PollTimeout`.

## Limits of this stage

- Only the application queue is checked. The response of a request and the
  router's reader of the engine port have no log points. TLC fills them in.
- With two processes the doorbell decision is weak: the model may choose
  either depth bound.
- No crashes, no timeouts, no backlogged socket, one router queue.
- A log is one run. An accepted log does not show that other runs are right.
- The log points are inside the steps that they watch. They change the timing,
  so a race can hide.
- Only the 16 oldest events not yet taken can come next. This is enough for
  the router and a few application processes. With about 16 or more processes
  writing at once, a good log can be rejected.
- The time of a check grows with the load, not only with the length of the log.

## Tools

| Tool | What it does for this question | State here |
|---|---|---|
| TLA+ and TLC trace validation | Constrain the existing model with a log. Used by CCF and etcd in CI. | Tried, works |
| [Quint](https://quint.sh) 0.35.1 | TypeScript-like syntax. `verify` can use Apalache, TLC or Veil. Its documentation describes checking logs in one paragraph only. | Tried with TLC: same verdicts, much slower |
| [Specula](https://github.com/specula-org/Specula) | Coding agents write the model, the log points and the replay. The paper reports 249 bugs in 48 systems, at 19 to 168 USD per system. | Not run: paid |
| [OmniLink](https://arxiv.org/html/2601.11836) | TLA+ trace validation of concurrent C++ with time intervals. | Read only; no public code found in the part read |
| [P](https://p-org.github.io/P/whatisP/) with PObserve | Parses service logs and runs them through monitors written in P. | Read only; a second language for us |
| [FizzBee](https://fizzbee.io/testing/) | Python-like models. Drives the code from the model. The page does not describe checking of logs. | Read only |
| Veil (Lean), a Quint back end | Model checking and proofs. | Not tried |

Quint in detail: the model of the queue half is about 180 lines and reads
well. It accepted the base log and rejected the logs of the three broken
builds, the same as TLC on TLA+. But the log is a constant in the model, and
the run is far slower: about 200 s against 51 s for the 145-event log, and
340 s against about 1 s for one rejected log of 400 events. The 20-request,
2-process log did not finish in 7 minutes (TLC on TLA+: 5 s). It also means a second model
of the same code. The causes of the slowness were not studied, and another way
of writing the replay may do better.

## What others learned

- CCF: trace validation found three of the six bugs of the paper's table (one
  of them while a validation failure was investigated). The trace
  specification of the consensus took about two engineer-months. Depth-first
  search took a validation from about an hour to under a second.
  ([NSDI 2025](https://www.usenix.org/system/files/nsdi25-howard.pdf))
- Partial logs work, but omitted values make the check weaker and larger.
  ([Cirstea and others](https://arxiv.org/pdf/2404.16075))
- MongoDB stopped such a project after about 10 weeks: the snapshot of a
  threaded server was hard to take, and the model was too far from the code.
  Their advice is to log simple events and to keep model and code together
  from the start.
  ([MongoDB](https://mongodb.com/blog/post/engineering/conformance-checking-at-mongodb-testing-our-code-matches-our-tla-specs))

Our models already have one action for each atomic step, with the C symbol in
the comment. That is why this stage was small.

## Next steps

1. Log the response side (port queue and the router's reader). Then the three
   mutations that #166 names can be run.
2. Move the model and the trace specification to the master revision, and add
   the check to the CI of freeunit-model with the saved logs.
3. Log one crash case (`SIGKILL` of a worker), where the models found the bugs.
4. Decide where the log points live: a patch kept here, or a compile option in
   FreeUnit. The patch needs an update when the code around it moves.
