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

HERE = Path(__file__).parent


def schedule(fixed=False):
    loads = ("shared", "competing") if fixed else ("shared",)
    for block, order in enumerate(permutations(("first", "second", "window"))):
        for name in order:
            for load in loads if block % 2 == 0 else reversed(loads):
                yield block, name, "window" if name == "window" else "current", load


def validate(records, fixed):
    info, *rows = records
    original, *_ = read(HERE / "series.jsonl")
    require(info == {p: original["builds"][p + "/plain"] for p in ("current", "window")}, "wrong builds")
    for row, (block, name, policy, load) in zip(rows, schedule(fixed), strict=True):
        case = "fixed" if fixed else "crowded"
        require([row[k] for k in ("block", "name", "policy", "load", "kind", "case")]
                == [block, name, policy, load, "plain", case], "trial order")
        if fixed:
            require(row["batches"] == 640 and row["least"] == 40 and row["elapsed_ns"] < 10_000_000_000,
                    "unequal work or late completion")
            require(0 <= row["last_announced"] <= 16 and
                    row["reconnects"] == row["announced"] - row["last_announced"]
                    + row["noticed"] + row["lost"] + row["lost_new"], "reconnect count")
        audit(dict(row, case="crowded"))
    return rows


def cpu(row):
    return row["server_ns"] / 1000 / row["batches"]


def report(fixed):
    rows = validate(read(HERE / ("fixed.jsonl" if fixed else "cost.jsonl")), fixed)
    for load in sorted({r["load"] for r in rows}):
        runs = [r for r in rows if r["load"] == load]
        for name in ("current", "window"):
            same = [r for r in runs if r["policy"] == name]
            print(load, name, len(same), "launches, failed", sum(not r["passed"] for r in same),
                  "median us", round(median(map(cpu, same)), 1),
                  "peak KiB", max(r["peak_kib"] for r in same),
                  "median admission p99 ms", round(median(r["admission_p99_ms"] for r in same), 1))
            if fixed:
                print("median reconnects", median(r["reconnects"] for r in same))
        gaps, changes = [], []
        for block in range(6):
            costs = {r["name"]: cpu(r) for r in runs if r["block"] == block}
            a, b, trial = (costs[k] for k in ("first", "second", "window"))
            base = (a + b) / 2
            gaps.append(abs(a - b) / base)
            changes.append(trial / base - 1)
            print(block, *(round(c, 1) for c in (a, b, trial)))
        print(f"median baseline gap {median(gaps):.1%}, median change {median(changes):+.1%}")
    return all(r["passed"] for r in rows)


def run(work, fixed):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(cpus, "missing CPU")
    os.sched_setaffinity(0, {cpus[0]})
    apps = {name: work.resolve() / name / "plain/examples/blood/probe" for name in ("current", "window")}
    print(json.dumps({k: sha256(v.read_bytes()).hexdigest() for k, v in apps.items()}), flush=True)
    passed = True
    for block, name, policy, load in schedule(fixed):
        case = "fixed" if fixed else "crowded"
        row = launch(apps[policy], (block, case, load, "plain", policy), cpus)
        print(json.dumps(dict(name=name, **row), separators=(",", ":")), flush=True)
        passed &= row["passed"]
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, nargs="?")
    parser.add_argument("--fixed", action="store_true")
    args = parser.parse_args()
    ok = run(args.work, args.fixed) if args.work else report(args.fixed)
    raise SystemExit(int(not ok))
