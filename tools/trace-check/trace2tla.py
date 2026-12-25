#!/usr/bin/env python3
"""Turn a NXT_FORMAL_TRACE log into FreeUnitTraceData.tla and its .cfg.

usage: trace2tla.py trace.log outdir
"""
import sys

MODEL_CONSTANTS = """\
SPECIFICATION TraceSpec
CONSTANTS
    Workers = {%(workers)s}
    Reqs = {%(reqs)s}
    NoWorker = 0
    NoReq = 0
    NSlots = %(slots)d
    Bounds = {%(bounds)s}
    SockCap = %(slots)d
    Plan <- PlanSQ
    MaxCrashes = 0
    CrashAt = {}
    LimitTimeout = FALSE
    AckTimers = FALSE
    ClaimBeforeFree = TRUE
    ReaderRecheck = TRUE
    DrainBeforeSocket = TRUE
    MarkerFirst = TRUE
    RearmOnClose = TRUE
CONSTRAINT Progressed
INVARIANTS
    NotAccepted
    ExclusiveOwnership
    RetractedNeverRun
    AnsweredOnce
    SlotsExclusive
    OrderOK
    OneSuspended
CHECK_DEADLOCK FALSE
"""


def main(log, outdir):
    lines = [line.split() for line in open(log) if line.strip()]
    events = sorted(
        ((int(t0), int(t1), int(pid), ev, int(a), int(b))
         for t0, t1, pid, ev, a, b in lines))

    # TLC integers are 32 bit: keep only the order of the time stamps.
    stamps = sorted({t for e in events for t in e[:2]})
    rank = {t: n for n, t in enumerate(stamps)}

    reqs, workers, records = {}, {}, []
    for t0, t1, pid, ev, a, b in events:
        r = w = 0
        if ev.startswith("W_"):
            w = workers.setdefault(pid, len(workers) + 1)
        else:
            stream = a
            r = reqs.setdefault(stream, len(reqs) + 1)
            a = b
        # Slots count from 1 in the model, and 0 stands for "ring empty".
        if ev in ("R_Alloc", "W_Dequeue", "W_Free"):
            a += 1
        elif ev == "W_Claim":
            a = b
        records.append('[ev |-> "%s", t0 |-> %d, t1 |-> %d, r |-> %d, '
                       'w |-> %d, a |-> %d]'
                       % (ev, rank[t0], rank[t1], r, w, a))

    if not reqs or not workers:
        sys.exit("no request or no worker in the log")

    with open(outdir + "/FreeUnitTraceData.tla", "w") as f:
        f.write("---- MODULE FreeUnitTraceData ----\n"
                "EXTENDS Sequences\n\nTrace == <<\n    "
                + ",\n    ".join(records) + "\n>>\n====\n")

    # A slot of the real queue (131072 of them) is not reused in a short log.
    slots = len(reqs) + 1
    with open(outdir + "/FreeUnitAppQueueTrace.cfg", "w") as f:
        f.write(MODEL_CONSTANTS % {
            "workers": ", ".join(str(n) for n in workers.values()),
            "reqs": ", ".join(str(n) for n in reqs.values()),
            "slots": slots,
            "bounds": ", ".join(str(n + 1) for n in range(len(workers)))})

    print("%d events, %d requests, %d workers"
          % (len(records), len(reqs), len(workers)))


if __name__ == "__main__":
    main(*sys.argv[1:])
