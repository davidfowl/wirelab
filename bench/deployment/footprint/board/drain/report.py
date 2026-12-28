"""Apply the unchanged memory and latency gates to both close paths."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..nginx.phases import report as phases
from ..report import factors, native
from .capture import ARMS, HERE, SMALL, artifacts, require, run, schedule, shared, validate

capacity = native.capacity
SMALL_APP = "4b320efe7820b189dffff1521588f30f7ee7add7c3d660d51506717030eeb1ab"


def archive():
    reference, _ = factors.read(phases.HERE / "trials.jsonl")
    stock = {k: v for k, v in reference.items() if k == "client" or k.startswith("stock/")}
    return {**stock, "small/Http11.dll": SMALL, "small/Apps.dll": stock["stock/Apps.dll"],
            "small/Store": SMALL_APP}


def check(pins, rows):
    for row, plan in zip(rows, schedule(), strict=True):
        require((row["batch"], row["arm"]) == plan, "wrong order")
        phases.prior.accounting(row)

    def jobs(mode, *, arms):
        return ((batch, arm, shared.PEERS) for batch, arm in schedule())

    with (shared.placement("one"), patch.object(native.capture, "jobs", jobs),
          patch.object(native.capture, "validate", validate)):
        return native.validate(pins, rows, arms=ARMS, builds=ARMS[:2])


def compare(rows):
    index = {(r["batch"], r["arm"], "one"): r for r in rows}
    with patch.object(capacity, "ARMS", ARMS):
        decisions = capacity.gates(index, "one")
    factors.parent.first.verify(decisions)
    print(len(decisions), "CPU and memory decisions matched Lean")
    print("per launch median close CPU us/socket, open MiB by group, empty MiB, whole CPU us/GET,",
          "final server/driver us/GET, scheduled p99 ms, late waves by group, throttles")
    for arm in ARMS:
        launches = [index[n, arm, "one"] for n in capacity.BATCHES]
        values, waves, throttles = factors.samples(launches)
        groups = [g for r in launches for g in r["cycles"]]
        count = sum((capacity.counts(g) for g in groups), Counter())
        late_before_write = sum(p[0] + p[1] for g in groups for p in g["progress"])
        print(arm, round(median(native.close(r) for r in launches) / (run.GROUPS * shared.PEERS * 1000), 3),
              *values, waves, throttles)
        print("  late GETs, of those before write", count["late"], late_before_write)
    triples = [[native.close(index[n, arm, "one"]) for arm in ARMS] for n in capacity.BATCHES]
    changes = [200 * b / (a + c) - 100 for a, b, c in triples]
    print("close CPU change % vs control mean by round", *(round(x, 2) for x in changes))
    print("median %", round(median(changes), 2), "rounds below both",
          sum(b < min(a, c) for a, b, c in triples), "max control gap %",
          round(max(200 * abs(a - c) / (a + c) for a, _, c in triples), 2))


def report(root):
    pins, rows = factors.read(root / "trials.jsonl")
    require(pins == (archive() if root == HERE else artifacts(root)), "different builds")
    windows = check(pins, rows)
    totals = phases.verify(rows)
    with shared.placement("one"):
        factors.replay(windows)
    capacity.streaks(windows)
    print(sum(shared.PEERS + g["checked"] + g["final_checked"] for g in windows), "GETs checked")
    print("mean CPU us/socket setup first timed reuse close remainder whole")
    for arm in ARMS:
        group = [t for r, t in zip(rows, totals, strict=True) if r["arm"] == arm]
        columns = [sum(col) / (1000 * len(group) * run.GROUPS * shared.PEERS)
                   for col in zip(*group, strict=True)]
        print(arm, *(round(v, 3) for v in (*columns[1:], columns[0])))
    compare(rows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
