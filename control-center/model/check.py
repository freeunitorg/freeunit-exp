#!/usr/bin/env python3
"""Run the TLC checks of AgentIntake.tla and compare each result with the expected one.

Same convention as formal/tla/check.py of the freeunit-model repository.  Each
check is a configuration file, some constants that replace the values in that
file, and the expected result: "pass", or the name of the invariant that TLC
must report as violated, or "temporal" for a violated liveness property.  A
check that expects a violation runs with one TLC worker, so that TLC reports
the same violation on every run.  A mutant that TLC does not reject is a blind
spot of the model, so a check that expects a violation fails when the model
passes.

This file has no dependency on the rest of that repository, so the directory
can move as it is.

Each run also writes assumptions.json (schema 1, see README.md): the constants,
the fairness conditions and the result of every check, so that the assumptions
of a verdict are output and not only a comment in the header.  It goes to the
--out directory, or else to the --keep directory, or else to the log directory.

Usage:
    TLA2TOOLS=/path/to/tla2tools.jar python3 check.py [--set quick|full] [--out DIR] [NAME...]

"quick" has the design checks and the mutants.  "full" adds the witnesses: each
one is an invariant that must fail, to show that the states it names can be
reached.

The exit status is 0 only when every selected check gives its expected result.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Version of assumptions.json.  A reader ignores keys that it does not know.
SCHEMA = 1

# What the model does NOT claim.  Copied from the header of AgentIntake.tla.
NOT_PROVEN = [
    "Bounded: only the interleavings inside the constants of each"
    " configuration are checked.",
    "Design rules only: a pass does not show that code follows them.",
    "QueueDrains (liveness) holds only under the fairness conditions listed.",
    "Not modelled: the webhook signature check, the content of the sanitiser"
    " and of the classifier, network time, loss of the dedupe store other"
    " than by cursor loss, a maintainer word bound to one sha, the"
    " confidentiality of the buses.",
    "The event path and the pull request path share no variables: a vote does"
    " not depend on a routed event.",
]

# (name, set, module, configuration, overrides, expected)
#
# The override "@INVARIANTS" replaces the list of invariants of the file.
#
# The property that a mutant must break is in the last column.  The README
# lists the same pairs with the claim of the risk assessment that each one
# supports.
CHECKS = [
    # The design: every property holds.
    ("events", "quick", "AgentIntake", "AgentIntake_events.cfg", {}, "pass"),
    ("pr", "quick", "AgentIntake", "AgentIntake_pr.cfg", {}, "pass"),
    ("live", "quick", "AgentIntake", "AgentIntake_live.cfg", {}, "pass"),

    # The liveness check needs the fairness assumption for the classifier.
    ("live-needs-fairness", "quick", "AgentIntake", "AgentIntake_noup.cfg", {},
     "temporal"),

    # Mutants of the event path.  Each one sets one switch to FALSE.
    ("mut-CheckAuthor", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"CheckAuthor": "FALSE"}, "NoOutsideToPrivate"),
    ("mut-Sanitise", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"Sanitise": "FALSE"}, "NoRawOutsideText"),
    # No cursor loss here, so that only the dedupe key is tested.
    ("mut-DedupeKey", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"DedupeKey": "FALSE", "MaxLoss": "0"}, "ExactlyOnceEffect"),
    ("mut-StopWhenDown", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"StopWhenDown": "FALSE"}, "StopSafe"),
    # Two events wait in the queue; the router takes the newest one first.
    ("mut-FifoOrder", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"FifoOrder": "FALSE"}, "StopSafe"),
    ("mut-KeepSeenOnLoss", "quick", "AgentIntake", "AgentIntake_events.cfg",
     {"KeepSeenOnLoss": "FALSE"}, "CursorLossSafe"),

    # Mutants of the pull request path.
    ("mut-ExclusiveLease", "quick", "AgentIntake", "AgentIntake_pr.cfg",
     {"ExclusiveLease": "FALSE"}, "SingleOwner"),
    ("mut-CheckLeaseSha", "quick", "AgentIntake", "AgentIntake_pr.cfg",
     {"CheckLeaseSha": "FALSE"}, "PushOnFreshLease"),
    ("mut-FreshVotesOnly", "quick", "AgentIntake", "AgentIntake_pr.cfg",
     {"FreshVotesOnly": "FALSE"}, "VotesStale"),
    ("mut-MergeOnlyByMaintainer", "quick", "AgentIntake", "AgentIntake_pr.cfg",
     {"MergeOnlyByMaintainer": "FALSE"}, "QuorumNeverMerges"),

    # Witnesses: the states that the properties talk about can be reached.
    ("witness-PrivBus", "full", "AgentIntake", "AgentIntake_events.cfg",
     {"@INVARIANTS": "WitnessPrivBus"}, "WitnessPrivBus"),
    ("witness-PubBus", "full", "AgentIntake", "AgentIntake_events.cfg",
     {"@INVARIANTS": "WitnessPubBus"}, "WitnessPubBus"),
    ("witness-DownWithQueue", "full", "AgentIntake", "AgentIntake_events.cfg",
     {"@INVARIANTS": "WitnessDownWithQueue"}, "WitnessDownWithQueue"),
    ("witness-Replay", "full", "AgentIntake", "AgentIntake_events.cfg",
     {"@INVARIANTS": "WitnessReplay"}, "WitnessReplay"),
    ("witness-Quorum", "full", "AgentIntake", "AgentIntake_pr.cfg",
     {"@INVARIANTS": "WitnessQuorum"}, "WitnessQuorum"),
    ("witness-Merged", "full", "AgentIntake", "AgentIntake_pr.cfg",
     {"@INVARIANTS": "WitnessMerged"}, "WitnessMerged"),
    ("witness-Pushed", "full", "AgentIntake", "AgentIntake_pr.cfg",
     {"@INVARIANTS": "WitnessPushed"}, "WitnessPushed"),
]


def override(cfg_text, name, value):
    """Replace the value of constant "name"."""
    out = []
    found = False

    for line in cfg_text.split("\n"):
        m = re.match(r"^(\s+)" + re.escape(name) + r"\s*(=|<-)", line)
        if m:
            found = True
            out.append(f"{m.group(1)}{name} {m.group(2)} {value}")
        else:
            out.append(line)

    if not found:
        raise SystemExit(f"constant {name} is not in the configuration")

    return "\n".join(out)


def read_constants(cfg_text):
    """Return {name: value} for the CONSTANTS section of a configuration."""
    consts = {}
    inside = False
    name = None

    for line in cfg_text.split("\n"):
        if line.startswith("\\*"):
            continue
        if re.match(r"^CONSTANTS?\b", line):
            inside = True
            name = None
            continue
        if inside and line and not line[0].isspace():
            inside = False
            name = None
            continue
        if not inside:
            continue
        m = re.match(r"^\s+(\w+)\s*(=|<-)\s*(.*)$", line)
        if m:
            name = m.group(1)
            consts[name] = m.group(3).strip()
        elif name and line.strip():
            consts[name] += " " + line.strip()

    return consts


def specification_of(cfg_text):
    m = re.search(r"^SPECIFICATION\s+(\w+)", cfg_text, re.M)
    return m.group(1) if m else None


def definitions(module_text):
    """Return {name: body} for the top-level definitions of a TLA+ module."""
    defs = {}
    cur = None

    for line in module_text.split("\n"):
        m = re.match(r"^(\w+)(\([^)]*\))?\s*==(.*)$", line)
        if m:
            cur = m.group(1)
            defs[cur] = m.group(3)
        elif cur and (line == "" or line[0] in " \t"):
            defs[cur] += "\n" + line
        else:
            cur = None

    return defs


def _balanced(text, start):
    """Return text[start:end] up to the closing parenthesis of the first group."""
    depth = 0

    for i in range(text.index("(", start), len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return " ".join(text[start:i + 1].split())

    return " ".join(text[start:].split())


def fairness_of(defs, spec):
    """The WF and SF conditions of a specification, or "none"."""
    found = []
    seen = set()

    def walk(name):
        if name in seen or name not in defs:
            return
        seen.add(name)
        body = re.sub(r"\\\*.*", "", defs[name])
        for m in re.finditer(r"\b(WF|SF)_\w+\s*\(", body):
            text = _balanced(body, m.start())
            if text not in found:
                found.append(text)
        for ident in re.findall(r"[A-Za-z_]\w*", body):
            walk(ident)

    if spec:
        walk(spec)

    return "; ".join(found) if found else "none"


def tlc_version(log):
    m = re.search(r"TLC2 Version (.+)", log)
    return m.group(1).strip() if m else None


def git_commit(directory):
    """The commit of the checkout, or None when it is not known."""
    try:
        out = subprocess.run(["git", "-C", str(directory), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None

    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() \
        else None


def distinct_states(text):
    return int(text.replace(",", "")) if text.replace(",", "").isdigit() \
        else None


def assumes_line(consts, spec_fairness):
    pairs = "; ".join(f"{k}={v}" for k, v in consts.items())
    return f"assumes: {pairs}; fairness: {spec_fairness}"


def write_assumptions(out_dir, modules, records, tlc, commit, not_proven):
    """Write assumptions.json (schema 1) and return its name.

    records: one dict per check that ran, with the keys name, module, config,
    specification, base (constants of the file), overrides, fairness,
    expected, actual, states, seconds.
    """
    configs = sorted({r["config"] for r in records})
    constants = {}
    fairness = {}

    for r in records:
        constants.setdefault(r["config"], r["base"])
        fairness.setdefault(f"{r['module']}.{r['specification']}",
                            r["fairness"])

    data = {
        "schema": SCHEMA,
        "model": ",".join(sorted(modules)),
        "config": configs,
        "tlc": tlc,
        "model_commit": commit,
        "constants": constants,
        "fairness": fairness,
        "checks": [
            {
                "name": r["name"],
                "module": r["module"],
                "config": r["config"],
                "specification": r["specification"],
                "overrides": r["overrides"],
                "expected": r["expected"],
                "actual": r["actual"],
                "states_distinct": distinct_states(r["states"]),
                "seconds": round(r["seconds"], 1),
            }
            for r in records
        ],
        "blind_spots": [
            r["name"] for r in records
            if r["expected"] != "pass" and r["actual"] == "pass"
        ],
        "not_proven": not_proven,
    }

    path = Path(out_dir) / "assumptions.json"
    path.write_text(json.dumps(data, indent=2) + "\n")

    return path.name


def set_invariants(cfg_text, names):
    """Replace the invariants of the file by the given names."""
    out = []
    skip = False

    for line in cfg_text.split("\n"):
        if line.startswith("INVARIANTS"):
            out.append("INVARIANTS")
            out.extend(f"    {n}" for n in names.split())
            skip = True
            continue
        if skip and line.startswith(" "):
            continue
        skip = False
        out.append(line)

    return "\n".join(out)


def result(log):
    m = re.search(r"Error: Invariant (\w+) is violated", log)
    if m:
        return m.group(1)
    if "Error: Deadlock reached" in log:
        return "deadlock"
    if "Error: Temporal properties were violated" in log:
        return "temporal"
    if "Model checking completed. No error has been found." in log:
        return "pass"
    m = re.search(r"Error: (.*)", log)
    return "error: " + (m.group(1) if m else "no result")


def states(log):
    m = re.findall(r"([\d,]+) distinct states found", log)
    return m[-1] if m else "?"


def run(jar, workers, check, tmp):
    name, _, module, cfg, overrides, expected = check
    text = (HERE / cfg).read_text()
    base = read_constants(text)

    for k, v in overrides.items():
        if k == "@INVARIANTS":
            text = set_invariants(text, v)
        else:
            text = override(text, k, v)

    cfg_path = Path(tmp) / f"{name}.cfg"
    cfg_path.write_text(text)

    if expected != "pass":
        workers = 1

    t0 = time.monotonic()
    proc = subprocess.run(
        ["java", "-XX:+UseParallelGC", "-cp", jar, "tlc2.TLC",
         "-workers", str(workers), "-cleanup",
         "-metadir", str(Path(tmp) / f"{name}.states"),
         "-config", str(cfg_path), f"{module}.tla"],
        cwd=HERE, capture_output=True, text=True)
    dt = time.monotonic() - t0
    log = proc.stdout + proc.stderr
    got = result(log)

    (Path(tmp) / f"{name}.log").write_text(log)

    return {
        "got": got,
        "states": states(log),
        "seconds": dt,
        "tlc": tlc_version(log),
        "consts": read_constants(text),
        "base": base,
        "spec": specification_of(text),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["quick", "full"], default="quick")
    ap.add_argument("--workers", default="auto")
    ap.add_argument("--keep", help="directory for the logs and the traces")
    ap.add_argument("--out", help="directory for assumptions.json"
                    " (default: the --keep directory or the log directory)")
    ap.add_argument("names", nargs="*")
    args = ap.parse_args()

    jar = os.environ.get("TLA2TOOLS")
    if not jar:
        raise SystemExit("set TLA2TOOLS to the path of tla2tools.jar")

    if args.names:
        checks = [c for c in CHECKS if c[0] in args.names]
    else:
        checks = [c for c in CHECKS if c[1] == "quick" or args.set == "full"]

    # TLC runs in this directory, so a relative --keep must be absolute.
    tmp = os.path.abspath(args.keep or tempfile.mkdtemp(prefix="tlc-"))
    Path(tmp).mkdir(parents=True, exist_ok=True)
    out = os.path.abspath(args.out) if args.out else tmp
    Path(out).mkdir(parents=True, exist_ok=True)

    defs = {}
    records = []
    modules = set()
    tlc = None
    failed = 0
    total = 0.0
    print("| Check | Expected | Result | Distinct states | Time |")
    print("| --- | --- | --- | ---: | ---: |")

    try:
        for check in checks:
            name, _, module, cfg, overrides, expected = check
            r = run(jar, args.workers, check, tmp)
            total += r["seconds"]
            tlc = tlc or r["tlc"]
            modules.add(module)

            if module not in defs:
                defs[module] = definitions(
                    (HERE / f"{module}.tla").read_text())

            records.append({
                "name": name, "module": module, "config": cfg,
                "specification": r["spec"], "base": r["base"],
                "consts": r["consts"], "overrides": overrides,
                "fairness": fairness_of(defs[module], r["spec"]),
                "expected": expected, "actual": r["got"],
                "states": r["states"], "seconds": r["seconds"],
            })

            ok = r["got"] == expected
            failed += not ok
            mark = "" if ok else " **FAIL**"
            print(f"| {name} | {expected} | {r['got']}{mark} | {r['states']}"
                  f" | {r['seconds']:.1f} s |", flush=True)
    finally:
        # The file is written also when a check fails or the run stops early.
        if records:
            wrote = write_assumptions(out, modules, records, tlc,
                                      git_commit(HERE), NOT_PROVEN)

    print(f"\nTotal time: {total:.1f} s")
    print("\nAssumptions of each check (also in " + wrote + "):")

    for r in records:
        print(f"- {r['name']}: "
              + assumes_line(r["consts"], r["fairness"]))

    print(f"\nLogs and traces: {tmp}")
    print(f"Assumptions: {Path(out) / wrote}")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
