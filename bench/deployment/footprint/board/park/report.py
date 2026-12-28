"""Reconcile the gated process clock. Never subtract the driver's elapsed time."""
from collections import Counter
from itertools import pairwise
from pathlib import Path
from statistics import median
import subprocess
import argparse
from unittest.mock import patch

from ..nginx.phases import report as phases
from ..report import factors, native
from . import orders
from .capture import APP, ARMS, HERE, LIB, PEERS, STEPS, artifacts, key, require, schedule, shared, validate

ARCHIVE = {"Http11.dll": LIB, "Apps.dll": APP,
           "client": "ae4edce8df9fbb2fb5fc70051ab8126e02e0ccb3f399e99251febbc48c9d79d2",
           "board": "9adf48a14144afcd396c0c4313ed6673d2f7ae0c7c2f4a017032e3bd19464aa9"}


def check(pins, rows, reverse=False):
    for row, plan in zip(rows, schedule(reverse), strict=True):
        require((row["batch"], row["arm"]) == plan, "launch order")
        phases.ledger(row)
        stages = STEPS if row["arm"].endswith("Steps") else STEPS[-1:]
        expected = [["dialed", PEERS], *[[s, PEERS] for s in stages], ["warm", PEERS], ["checked", PEERS]]
        previous = [0] * 4
        for g in row["cycles"]:
            require(g["marks"] == expected, "incomplete supervisor marks")
            require(type(g["dial_ns"]) is int and g["dial_ns"] > 0, "missing dial time")
            stamps, counters = g["admission_ns"], g["counters"]
            require(len(stamps) == len(counters) == len(stages) + 1
                    and all(type(t) is int and t >= 0 for t in stamps)
                    and all(a <= b for a, b in pairwise(stamps))
                    and [stamps[:1], stamps[-1:]] == g["spans"]["setup"], "admission clock")
            for point in counters:
                require(len(point) == 4 and all(type(v) is int and before <= v
                        for before, v in zip(previous, point, strict=True))
                        and point[0] > 0 and point[1] >= point[2] >= point[3], "GC counters")
                previous = point

    def jobs(mode, *, arms):
        return ((batch, arm, PEERS) for batch, arm in schedule(reverse))

    with (shared.placement("one"), patch.object(native.capture, "jobs", jobs),
          patch.object(native.capture, "validate", validate), patch.object(shared.run, "key", key)):
        return native.validate(pins, rows, arms=ARMS, builds=ARMS)


def deltas(samples):
    return [samples[-1] - samples[0], *(b - a for a, b in pairwise(samples))]


def splits(groups):
    lines, expected = [], []
    for g in groups:
        for samples in (g["admission_ns"], [c[0] for c in g["counters"]]):
            lines.append(" ".join(map(str, samples)))
            expected.append(deltas(samples))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Phases.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=90)
    require([list(map(int, x.split())) for x in result.splitlines()] == expected, "Lean phase totals")
    print(len(lines), "CPU and allocation splits matched Lean")


def total(row, field):
    def measure(g):
        if field == "bytes":
            return g["counters"][-1][0] - g["counters"][0][0]
        return g["admission_ns"][-1] - g["admission_ns"][0]
    return sum(measure(g) for g in row["cycles"])


def summarize(rows):
    index = {(r["batch"], r["arm"]): r for r in rows}
    for arm in ARMS:
        trials = [r for r in rows if r["arm"] == arm]
        groups = [g for r in trials for g in r["cycles"]]
        print(arm, "dial elapsed ms median per group", round(median(g["dial_ns"] for g in groups)/1e6, 3),
              "groups above 1s", sum(g["dial_ns"] > 1_000_000_000 for g in groups))
        print("  mean per socket, total then", *(STEPS if arm.endswith("Steps") else ("parked",)))
        for name, values, scale in (
            ("CPU us", [g["admission_ns"] for g in groups], 1000),
            ("allocated B", [[c[0] for c in g["counters"]] for g in groups], 1),
        ):
            print(" ", name, *(round(sum(col)/(scale * PEERS * len(groups)), 3)
                               for col in zip(*map(deltas, values), strict=True)))
        if arm.endswith("Steps"):
            for label, select, interval in (
                ("CPU through accepted", lambda g: g["admission_ns"], 1),
                ("allocation from open to parked", lambda g: [c[0] for c in g["counters"]], 5),
            ):
                costs = [deltas(select(g)) for g in groups]
                print(" ", label, "% of total, cohorts with largest charge",
                      round(100 * sum(c[interval] for c in costs) / sum(c[0] for c in costs), 2),
                      sum(c[interval] == max(c[1:]) for c in costs), "/", len(costs))
        print("  collections", *(sum(g["counters"][-1][i] - g["counters"][0][i] for g in groups)
                                 for i in (1, 2, 3)))
        print("  median parked MiB by group",
              *(round(median(r["cycles"][i]["connected"]["pss"]["Pss"] for r in trials)/1024, 3)
                for i in range(shared.run.GROUPS)))
        values, waves, throttles = factors.samples(trials)
        counts = sum((native.capacity.counts(g) for g in groups), Counter())
        print("  median end PSS by group, empty PSS, whole CPU, final server/driver CPU, scheduled p99",
              *values)
        print("  late waves by group, throttles, late GETs, of which before write",
              waves, throttles, counts["late"], sum(p[0]+p[1] for g in groups for p in g["progress"]))
    for a, b in (("watch", "net"), ("watchSteps", "watch"), ("netSteps", "net")):
        for field in ("cpu", "bytes"):
            changes = [100 * (total(index[n, a], field) / total(index[n, b], field) - 1)
                       for n in range(1, 5)]
            print(a, "vs", b, field, "median %", round(median(changes), 2),
                  "by batch", *(round(x, 2) for x in changes))


def report(root, reverse):
    filename = "reverse.jsonl" if root == HERE and reverse else "trials.jsonl"
    pins, rows = factors.read(root / filename)
    require(pins == (ARCHIVE if root == HERE else artifacts(root)), "different builds")
    groups = check(pins, rows, reverse)
    phases.verify(rows)
    splits(groups)
    # A trace describes one cohort. Check physical launch order above,
    # then use batch order for the identical supervisor protocol.
    text = orders.render(rows[::-1] if reverse else rows)
    if root == HERE:
        require(text == Path("spec/vigil/traces/park.trace").read_text(), "archived supervisor trace")
    orders.judge(text)
    with shared.placement("one"):
        factors.replay(groups)
    native.capacity.streaks(groups)
    print(sum(PEERS + g["checked"] + g["final_checked"] for g in groups), "GETs checked")
    summarize(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    report(args.root.resolve(), args.reverse)
