"""Distinguish elapsed dial waves, server setup CPU and HTTP timing."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from .. import report as park
from ..report import PEERS, factors, native, phases
from .capture import APP, ARMS, HERE, artifacts, board, key, limit, require, run, schedule, shared, validate

ARCHIVE = {"Apps.dll": APP, "Http11.dll": board.LIBRARY, "client": park.ARCHIVE["client"],
           "board": "14a641f8580c1522bed2019786a3afa6f16b9d6ec9cbe6f13a991351d2aea668"}
capacity = native.capacity


def check(pins, rows):
    for row, plan in zip(rows, schedule(), strict=True):
        require((row["batch"], row["arm"]) == plan, "launch order")
        phases.ledger(row)
        for g in row["cycles"]:
            require(type(g["dial_ns"]) is int and g["dial_ns"] > 0, "dial time")
            require(g["limit"] == limit(row["arm"]), "listener backlog")

    def jobs(mode, *, arms):
        return ((batch, arm, PEERS) for batch, arm in schedule())

    with (shared.placement("one"), patch.object(native.capture, "jobs", jobs),
          patch.object(native.capture, "validate", validate), patch.object(run, "key", key)):
        return native.validate(pins, rows, arms=ARMS, builds=ARMS)


def setup(g):
    start, finish = g["spans"]["setup"]
    return finish[0] - start[0]


def summarize(rows):
    index = {(r["batch"], r["arm"], "one"): r for r in rows}
    with patch.object(capacity, "ARMS", ARMS):
        decisions = capacity.gates(index, "one")
    factors.parent.first.verify(decisions)
    print(len(decisions), "paired CPU and PSS gates matched Lean")
    for arm in ARMS:
        trials = [index[n, arm, "one"] for n in capacity.BATCHES]
        groups = [g for r in trials for g in r["cycles"]]
        dial = [g["dial_ns"]/1e6 for g in groups]
        print(arm, "backlog", limit(arm), "dial wave ms, min / median / max, above 1s",
              *(round(x, 3) for x in (min(dial), median(dial), max(dial))), sum(t > 1000 for t in dial))
        print("  dial wave ms by group", *(round(t, 1) for t in dial))
        print("  median setup us/socket, connected PSS MiB by group",
              round(median(map(setup, groups)) / (PEERS * 1000), 3),
              *(round(median(r["cycles"][i]["connected"]["pss"]["Pss"] for r in trials)/1024, 3)
                for i in range(run.GROUPS)))
        values, waves, throttles = factors.samples(trials)
        counts = sum((capacity.counts(g) for g in groups), Counter())
        print("  end MiB, empty MiB, whole CPU, final server/driver CPU us/GET, p99 ms", *values)
        print("  late waves, throttles, late GETs, before write", waves, throttles,
              counts["late"], sum(p[0] + p[1] for g in groups for p in g["progress"]))
    for label, measure in (("dial", lambda g: g["dial_ns"]), ("setup", setup)):
        totals = [[sum(measure(g) for g in index[n, arm, "one"]["cycles"]) for arm in ARMS]
                  for n in capacity.BATCHES]
        changes = [200 * c / (a + b) - 100 for a, c, b in totals]
        print(label, "paired % by batch", *(round(x, 2) for x in changes),
              "median", round(median(changes), 2), "below both", sum(c < min(a, b) for a, c, b in totals))


def report(root):
    pins, rows = factors.read(root / "trials.jsonl")
    require(pins == (ARCHIVE if root == HERE else artifacts(root)), "builds")
    groups = check(pins, rows)
    phases.verify(rows)
    with shared.placement("one"):
        factors.replay(groups)
    capacity.streaks(groups)
    print(sum(PEERS + g["checked"] + g["final_checked"] for g in groups), "GETs checked")
    summarize(rows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
