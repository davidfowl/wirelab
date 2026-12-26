"""Run the crowded workload against two independent launches of the same baseline."""
import argparse
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
from statistics import median

from ..clock.replay import read, require
from .run import launch
from .replay import audit


def schedule():
    for block, order in enumerate(permutations(("first", "second", "window"))):
        for name in order:
            yield block, name, "window" if name == "window" else "current"


def report(path):
    info, *rows = read(path)
    original, *_ = read(Path(__file__).with_name("series.jsonl"))
    require(info == {p: original["builds"][p + "/plain"] for p in ("current", "window")}, "wrong builds")
    costs = {}
    for row, (block, name, policy) in zip(rows, schedule(), strict=True):
        require([row[k] for k in ("block", "name", "policy", "load", "kind", "case")]
                == [block, name, policy, "shared", "plain", "crowded"], "trial order")
        audit(row)
        costs.setdefault(block, {})[name] = row["server_ns"] / 1000 / row["batches"]
    for name in info:
        runs = [r for r in rows if r["policy"] == name]
        print(name, len(runs), "launches, failed", sum(not r["passed"] for r in runs),
              "median us", round(median(r["server_ns"] / 1000 / r["batches"] for r in runs), 1),
              "peak KiB", max(r["peak_kib"] for r in runs))
    for block, c in costs.items():
        print(block, *(round(c[k], 1) for k in ("first", "second", "window")))
    return all(r["passed"] for r in rows)


def run(work):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(cpus, "missing CPU")
    os.sched_setaffinity(0, {cpus[0]})
    apps = {name: work.resolve() / name / "plain/examples/blood/probe" for name in ("current", "window")}
    print(json.dumps({k: sha256(v.read_bytes()).hexdigest() for k, v in apps.items()}), flush=True)
    passed = True
    for block, name, policy in schedule():
        row = launch(apps[policy], (block, "crowded", "shared", "plain", policy), cpus)
        print(json.dumps(dict(name=name, **row), separators=(",", ":")), flush=True)
        passed &= row["passed"]
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, nargs="?")
    args = parser.parse_args()
    ok = run(args.work) if args.work else report(Path(__file__).with_suffix(".jsonl"))
    raise SystemExit(int(not ok))
