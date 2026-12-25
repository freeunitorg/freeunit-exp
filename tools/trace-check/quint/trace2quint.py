#!/usr/bin/env python3
"""usage: trace2quint.py FreeUnitTraceData.tla FreeUnitAppQueueTrace.cfg out.qnt

Takes the output of trace2tla.py, so both checkers read the same events.
"""
import re
import sys

tla, cfg, out = sys.argv[1:]
events = re.findall(r'\[ev \|-> "(\w+)", t0 \|-> (\d+), t1 \|-> (\d+), '
                    r'r \|-> (\d+), w \|-> (\d+), a \|-> (\d+)\]',
                    open(tla).read())
text = open(cfg).read()
sets = {k: re.search(k + r" = \{(.*?)\}", text).group(1)
        for k in ("Workers", "Reqs")}
with open(out, "w") as f:
    f.write("module traceData {\n"
            "  type Event = { ev: str, t0: int, t1: int, r: int, w: int, "
            "a: int }\n"
            "  pure val WORKERS = Set(%s)\n"
            "  pure val REQS = Set(%s)\n"
            "  pure val TRACE: List[Event] = [\n" % (sets["Workers"],
                                                   sets["Reqs"]))
    f.write(",\n".join(
        '    { ev: "%s", t0: %s, t1: %s, r: %s, w: %s, a: %s }' % e
        for e in events))
    f.write("\n  ]\n}\n")
