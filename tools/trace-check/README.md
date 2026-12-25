# trace-check

Is a log of a running `unitd` a behaviour of the TLA+ model
`FreeUnitRoundTrip` of
[freeunit-model](https://github.com/andypost/freeunit-model)? A first stage
of #166. It covers the application queue only. The study is in
[docs/exp/trace-validation.md](../../docs/exp/trace-validation.md).

You need a JDK, `tla2tools.jar` (tested with release v1.8.0), Python 3, and
a checkout of freeunit-model.

## Check a saved log

```sh
./check.sh samples/baseline.log ../../../freeunit-model /path/to/tla2tools.jar
./check.sh samples/always-ring-under-load.log ../../../freeunit-model /path/to/tla2tools.jar
```

The first log is accepted (exit 0). The second is from a broken build and is
rejected (exit 1) with the first event that the model cannot take.

## Collect a new log

Build the server at the C revision of the model, with the log points. The
patch does nothing without `-DNXT_FORMAL_TRACE=1`.

```sh
git clone https://github.com/freeunitorg/freeunit src && cd src
git checkout f4c3d9de9
git apply /path/to/tools/trace-check/formal-trace.patch
./configure --tests --cc-opt="-DNXT_FORMAL_TRACE=1"
make -j4 unitd build/unit_app_test
cd ..
/path/to/tools/trace-check/collect.sh src 1 3 1 trace.log
```

The arguments of `collect.sh` are the number of application processes, of
requests and of parallel clients.

## Broken builds

Apply one patch of `mutants/` after `formal-trace.patch`. The check must
reject its log.

| Patch | Change | Load needed to see it |
|---|---|---|
| `free-before-claim` | the worker frees the slot, then claims the item | 3 requests, one at a time |
| `no-flag-clear` | a doorbell does not clear `notified` | 3 requests, one at a time |
| `always-ring` | the router rings when the queue says not to | 30 requests, 16 at once |

## The same check in Quint

`quint/appQueueTrace.qnt` is the application queue half written again in
[Quint](https://quint.sh). It was tried with Quint 0.35.1 and
`--backend tlc`. It is much slower than the TLA+ form and is here as the
record of the trial.

```sh
work=$(mktemp -d)
python3 trace2tla.py samples/baseline.log "$work"
python3 quint/trace2quint.py "$work"/FreeUnitTraceData.tla \
    "$work"/FreeUnitAppQueueTrace.cfg "$work"/traceData.qnt
cp quint/appQueueTrace.qnt "$work" && cd "$work"
quint verify --backend tlc --invariant notAccepted appQueueTrace.qnt
```

A counterexample means that the log is accepted. "No violation" means that it
is rejected.
