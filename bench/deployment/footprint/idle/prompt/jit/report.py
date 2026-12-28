"""Recompute the original JIT CPU delta and paired gate using both directions of rotation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess
from unittest.mock import patch

from bench.deployment.heap.sustained import report as history
from bench.scale.idle.report import require
from .. import input as reader
from ..report import aggregate, gates
from . import orders, placement
from .capture import builds, ORDERS, prior

HERE = Path(__file__).parent
ARCHIVE = "ad3a5cf4fbb2a07ab4e32356ab1fe309e21de10fedb85c5f63527da8c90997d6"
SPLITS = {"all": (1, 2, 3), "first": (1,), "later": (2, 3)}
NAMES = prior.NAMES


def check(pins, trials, idle):
    direct, shipping = pins["direct"], pins["shipping"]
    require(direct["jit/Http11.dll"] != shipping["jit/Http11.dll"] and
            direct | {"jit/Http11.dll": shipping["jit/Http11.dll"]} == shipping, "unmatched builds")
    # Use the original validators. Only the schedule grows to six batches.
    with patch.object(prior, "orders", lambda: iter(ORDERS)):
        rows, quiet = history.read(trials, idle)

    seen = set()
    for (_, arm, _), row in rows.items():
        pin = shipping if arm == "lazy" else direct
        require((row["client"], row["library"], row["app"]) ==
                (pin["active"], pin["jit/Http11.dll"], pin["jit/Store.dll"]), "build mismatch")
        require(type(row["client_cpu_ns"]) is int and row["client_cpu_ns"] > 0, "driver CPU")
        spans = tuple(row["wave_ns"])
        require(spans not in seen, "repeated wave history")
        seen.add(spans)
        end = 0
        for start, duration in zip(row["released_ns"], spans, strict=True):
            require(type(start) is int and start >= end, "overlapping waves")
            end = start + duration
        require(end <= row["wall_ns"], "completion after wall time")
    return rows, quiet


def read(root=None, separate=False):
    folder = root or (HERE / "separate" if separate else HERE)
    manifest = ((root or HERE) / "builds.json").read_bytes()
    pins = json.loads(manifest)
    if root:
        require(pins == builds(root), "changed binary")
        for name in ("direct", "shipping"):
            body = reader.Body(root / name / "jit/Http11.dll", "read-path", "Fill")
            reader.check(body, name == "shipping")
    else:
        require(sha256(manifest).hexdigest() == ARCHIVE, "changed archive manifest")
    with (folder / "trials.jsonl").open() as trials, (folder / "idle.jsonl").open() as idle:
        rows, quiet = check(pins, map(json.loads, trials), map(json.loads, idle))
    counters = placement.check(rows.values(), separate)
    if separate:
        print("separate CPUs, cgroup throttles and throttled µs", counters["throttles"], counters["throttled_us"])
    return rows, quiet


def paired(rows, cohorts):
    # Equal request counts per arm. PSS is one snapshot per process at
    # the last selected cohort, never a sum of successive observations.
    for batch in range(1, 7):
        cpu = [sum(rows[batch, arm, c]["cpu_ns"] for c in cohorts) for arm in NAMES]
        yield cpu + [rows[batch, arm, cohorts[-1]]["end_kib"] for arm in NAMES]


def omissions(records):
    return [aggregate(records[:i] + records[i+1:]) for i in range(len(records))]


def sensitivity(groups):
    # Python removes whole rows. Lean compares adjusted sums and proves
    # that this covers every possible single removal, including ties.
    data = "".join(" ".join(map(str, row[:3])) + "\n" for records in groups for row in records)
    answer = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Sensitivity.lean"],
                                     text=True, input=data, timeout=90).splitlines()
    expected = [str(max(omissions(records)) <= 1).lower() for records in groups]
    require(answer == expected, "Lean and Python disagree on sensitivity")


def report(root=None, separate=False):
    rows, quiet = read(root, separate)
    print(sum(r["checked"] for r in rows.values()), "timed GETs,",
          sum(r["checked"] for r in quiet.values()), "idle checks")
    orders.verify(list(rows.values()))
    groups = [list(paired(rows, cohorts)) for cohorts in SPLITS.values()]
    gates.verify(groups)
    sensitivity(groups)
    print("server, ready / before first GET / between GETs PSS MiB")
    for arm in NAMES:
        samples = [r for (_, a), r in quiet.items() if a == arm]
        print(arm, *(round(median(r[k] for r in samples) / 1024, 2)
                     for k in ("ready_kib", "cold_kib", "warm_kib")))
    for (name, cohorts), records in zip(SPLITS.items(), groups, strict=True):
        print(name, "pooled server/client us per GET, median GET/s, release/dispatch/exchange p99 ms,",
              "open/closed MiB")
        for arm in NAMES:
            samples = [r for (_, a, c), r in rows.items() if a == arm and c in cohorts]
            count = sum(r["checked"] for r in samples)
            cpu = [sum(r[k] for r in samples) / count / 1000 for k in ("cpu_ns", "client_cpu_ns")]
            rate = median(r["checked"] * 1e9 / r["wall_ns"] for r in samples)
            p99 = [median(r[k][1] for r in samples) / 1000 for k in ("release_us", "dispatch_us", "exchange_us")]
            pss = [median(r[k] for r in samples) / 1024 for k in ("end_kib", "closed_kib")]
            print(arm, *(round(x, 3) for x in [*cpu, rate, *p99, *pss]))
        changes = [100 * (gates.ratio(record[:3]) - 1) for record in records]
        print("CPU % by batch", [round(float(c), 2) for c in changes],
              "median", round(float(median(changes)), 2))
        print("total CPU % original order / reverse / all",
              *(round(float(aggregate(subset) - 1) * 100, 2)
                for subset in (records[:3], records[3:], records)))
        leave_one_out = omissions(records)
        print("total CPU % omitting one batch, min / max",
              *(round(float(val - 1) * 100, 2) for val in (min(leave_one_out), max(leave_one_out))))
        print("no total CPU increase after every single omission", max(leave_one_out) <= 1)
        print("no paired CPU increase, lower final open PSS in every batch", *gates.decision(records))
    overall = groups[0]
    passed = gates.decision(overall)[0] and aggregate(overall) <= 1
    print("PASS" if passed else "MISS", "all-cohort paired and total server CPU")
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", help="new capture with matching local builds")
    parser.add_argument("--require-cpu", action="store_true", help="exit 1 if either overall CPU test misses")
    parser.add_argument("--separate", action="store_true", help="require disjoint CPU placement samples")
    args = parser.parse_args()
    if not report(args.root, args.separate) and args.require_cpu:
        raise SystemExit(1)
