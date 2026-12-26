#!/usr/bin/env python3
"""Pin and watch the part of the OpenTelemetry semantic conventions FreeUnit uses.

  otel_semconv.py lock            write data/otel/semconv.lock.json from the
                                  version named in data/otel/subset.json
  otel_semconv.py check [TAG]     compare the lock with TAG (default: newest
                                  release tag); exit 1 when the subset changed

Needs git and PyYAML. The upstream repository is cloned into a temporary
directory and only its model/*.yaml files are read.
"""

import json
import pathlib
import subprocess
import sys
import tempfile

import yaml

REPO = "https://github.com/open-telemetry/semantic-conventions.git"
ROOT = pathlib.Path(__file__).resolve().parent.parent
SUBSET = ROOT / "data/otel/subset.json"
LOCK = ROOT / "data/otel/semconv.lock.json"


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          text=True).stdout


def newest_tag():
    tags = []
    for line in git("ls-remote", "--tags", "--refs", REPO).splitlines():
        tag = line.rsplit("/", 1)[1]
        parts = tag.lstrip("v").split(".")
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            tags.append((tuple(map(int, parts)), tag))
    return max(tags)[1]


def entry(item):
    kind = item.get("type") or item.get("instrument")
    out = {"stability": item.get("stability")}
    if isinstance(kind, dict):
        out["type"] = "enum"
        out["values"] = sorted(str(m["value"]) for m in kind["members"])
    else:
        out["type"] = kind
    if item.get("unit"):
        out["unit"] = item["unit"]
    if item.get("deprecated"):
        out["deprecated"] = item["deprecated"]
    return out


def definitions(tag):
    attrs, metrics = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        git("clone", "-q", "--depth", "1", "--branch", tag, REPO, tmp)
        for path in sorted(pathlib.Path(tmp, "model").rglob("*.yaml")):
            doc = yaml.safe_load(path.read_text())
            if not isinstance(doc, dict):
                continue
            for group in doc.get("groups") or []:
                if group.get("metric_name"):
                    metrics[group["metric_name"]] = entry(group)
                for item in group.get("attributes") or []:
                    if "id" in item and "type" in item:
                        attrs[item["id"]] = entry(item)
            for item in doc.get("attributes") or []:
                if isinstance(item, dict) and "key" in item:
                    attrs[item["key"]] = entry(item)
            for item in doc.get("metrics") or []:
                if isinstance(item, dict) and "name" in item:
                    metrics[item["name"]] = entry(item)
    return attrs, metrics


def take(tag):
    subset = json.loads(SUBSET.read_text())
    attrs, metrics = definitions(tag)
    return {
        "semconv": tag,
        "attributes": {a["name"]: attrs.get(a["name"])
                       for a in subset["attributes"]},
        "metrics": {m: metrics.get(m) for m in subset["metrics"]},
    }


def main(argv):
    command = argv[1] if len(argv) > 1 else ""

    if command == "lock":
        data = take(json.loads(SUBSET.read_text())["semconv"])
        missing = [name for kind in ("attributes", "metrics")
                   for name, value in data[kind].items() if value is None]
        if missing:
            sys.exit(f"not found in {data['semconv']}: {', '.join(missing)}")
        LOCK.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
        return 0

    if command == "check":
        old = json.loads(LOCK.read_text())
        new = take(argv[2] if len(argv) > 2 else newest_tag())
        print(f"lock {old['semconv']}, compared with {new['semconv']}")
        changed = 0
        for kind in ("attributes", "metrics"):
            for name in sorted(set(old[kind]) | set(new[kind])):
                before, after = old[kind].get(name), new[kind].get(name)
                if before != after:
                    changed += 1
                    print(f"{name}\n  was: {before}\n  now: {after}")
        print(f"{changed} change(s) in the subset")
        return 1 if changed else 0

    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
