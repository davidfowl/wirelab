"""Replay the original gates with two stock processes and a separate close clock."""
from collections import Counter
from functools import partial
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ....budget26.factors import report as factors
from ....budget26.factors.capacity import report as capacity
from . import capture
from .capture import ARMS, PEERS, require, run

HERE = Path(__file__).parent


def validate(pins, rows, *, probe=False, seen=None, arms=ARMS, builds=ARMS[:2]):
    with (patch.object(factors.inputs, "validate", partial(capture.validate, probe=probe, builds=builds)),
          patch.object(run, "jobs", partial(capture.jobs, arms=arms))):
        windows = factors.validate(pins, rows, probe, set() if seen is None else seen, confirm=not probe)
    for row in rows:
        measured = 0
        for group in row["cycles"]:
            cpu, wall = group["close_cpu_ns"], group["close_wall_ns"]
            require(type(cpu) is int and type(wall) is int and min(cpu, wall) > 0,
                    "missing close clock")
            require(("before_close" in group) == probe, "unexpected close instrumentation")
            if probe:
                # The extra counter sample is between final reuse and release.
                point = dict(group["end"], gc=group["before_close"])
                before = factors.snapshot(point, PEERS, 1, True, group["end"]["gc"])
                factors.snapshot(group["drained"], 0, 1, True, before)
            measured += group["cpu_ns"] + cpu
        require(measured <= row["total_cpu_ns"], "overlapping CPU windows")
    return windows


def close(row):
    return sum(g["close_cpu_ns"] for g in row["cycles"])


def summarize(trials, arms=ARMS):
    rows = {(r["cycles"][0]["senders"], r["batch"], r["arm"]): r for r in trials}
    gates = []
    for lanes in (4, PEERS):
        pairs = [[rows[lanes, n, arm] for arm in arms] for n in capacity.BATCHES]
        print(lanes, "senders. Median open MiB by group, empty MiB, whole CPU us/GET,",
              "last server and driver us/GET, scheduled p99 ms, late waves by group, throttles")
        for arm, launches in zip(arms, zip(*pairs, strict=True), strict=True):
            values, misses, throttles = factors.samples(launches)
            print(arm, *values, misses, throttles)
            counts = sum((capacity.counts(g) for r in launches for g in r["cycles"]), Counter())
            print("  first / continued misses, late GETs", counts["first"], counts["continued"], counts["late"])
        for index in range(run.GROUPS):
            data = [[factors.costs(row, index) for row in triple] for triple in pairs]
            verdict = factors.compare(data)
            print("group", index + 1, "paired %", *(f"{k} {float(c)*100:+.3f}{'' if ok else '*'}"
                                                  for k, (c, ok) in verdict.items()))
            for cpu, pss in (("cpu", "end"), ("total", "empty")):
                gates.append([[r[cpu] for r in triple] + [r[pss] for r in triple] for triple in data])
        print("final gate", all(ok for _, ok in verdict.values()))
        print("medians stock / candidate / repeat, paired %, largest stock gap %, six round changes %")
        for label, scale, get in (
            ("close us/socket", PEERS * run.GROUPS * 1000, close),
            ("timed us/GET", factors.TIMED * run.GROUPS * 1000,
             lambda r: sum(g["cpu_ns"] for g in r["cycles"])),
            ("whole us/GET", factors.ALL * 1000, lambda r: r["total_cpu_ns"]),
            ("last open MiB", 1024, lambda r: factors.costs(r)["end"]),
            ("empty MiB", 1024, lambda r: factors.costs(r)["empty"]),
            ("last GET/s", 1, lambda r: float(factors.costs(r)["rate"])),
            ("last dispatch p99 ms", 1000, lambda r: r["cycles"][-1]["dispatch_us"][1]),
            ("last exchange p99 ms", 1000, lambda r: r["cycles"][-1]["exchange_us"][1]),
            ("last scheduled p99 ms", 1000, lambda r: r["cycles"][-1]["scheduled_us"][1]),
        ):
            values = [[get(r) for r in triple] for triple in pairs]
            changes = factors.parent.changes(values)
            print("  below both / above both", sum(c < min(a, b) for a, c, b in values),
                  sum(c > max(a, b) for a, c, b in values))
            print(label, *(round(median(v) / scale, 3) for v in zip(*values, strict=True)),
                  round(100 * float(median(changes)), 3),
                  round(max(200 * abs(a-b)/(a+b) for a, _, b in values), 3),
                  [round(float(c)*100, 2) for c in changes])
    factors.parent.first.verify(gates)


def allocations(rows):
    n = PEERS * run.GROUPS
    print("Probe B/socket during release, B/socket including 18 GETs, final used MiB,",
          "last GC committed MiB, Gen 0/1/2 counts")
    for row in rows:
        groups = row["cycles"]
        end = row["empty"]["gc"]
        released = sum(g["drained"]["gc"]["allocated"] - g["before_close"]["allocated"] for g in groups)
        total = end["allocated"] - row["idle"]["gc"]["allocated"]
        print(row["batch"], groups[0]["senders"], row["arm"], round(released / n, 2),
              round(total / n, 2), round(end["used"] / 2**20, 3),
              round(end["lastCommitted"] / 2**20, 3), end["collections"])


def report(root):
    pins, rows = factors.read(root / "confirm.jsonl")
    other, probes = factors.read(root / "probe.jsonl")
    require(other["client"] == pins["client"] and len(set(other.values()) | set(pins.values())) == 7,
            "expected one driver and four native binaries")
    if root != HERE:
        require(capture.artifacts(root) == pins and capture.artifacts(root, True) == other,
                "different files")
    seen = set()
    windows = validate(pins, rows, seen=seen) + validate(other, probes, probe=True, seen=seen)
    factors.replay(windows)
    capacity.streaks(windows)
    summarize(rows)
    allocations(probes)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
