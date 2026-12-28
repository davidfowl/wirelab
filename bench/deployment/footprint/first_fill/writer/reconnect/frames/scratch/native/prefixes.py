"""Compare ordinary hosts and separate allocation probes at the same final width."""
import json
from pathlib import Path
from statistics import median
import sys

from ....report import base, require
from . import report
from .paused import PAUSE, PEERS, STEPS, DIRECT, followup, ordinary
from .run import ARMS


def check(rows, pins, extra=False):
    seen = set()
    plan = followup() if extra else ((n, arm, STEPS) for n, arm in ordinary())
    for row, (batch, label, steps) in zip(rows, plan, strict=True):
        arm = row["server"]
        require((row["batch"], arm) == (batch, label), "order")
        require(row["binary"] == pins[base.key("stock" if arm == "repeat" else arm)], "binary")
        require(row["checked"] == 3 * PEERS and row["peers"] == PEERS, "reuse")
        samples = row["samples"]
        require(list(samples) == [name for name, _ in steps], "prefix order")
        waits = tuple(p["wait_ns"] for p in samples.values())
        require(min(waits) >= PAUSE and waits not in seen, "short pause or duplicate launch")
        seen.add(waits)
        previous = 0
        gc = None
        for point in samples.values():
            require(type(point["cpu_ns"]) is int and point["cpu_ns"] >= previous, "CPU sample")
            previous = point["cpu_ns"]
            sample = {k: v for k, v in point.items() if k not in ("cpu_ns", "wait_ns")}
            gc = base.snapshot(sample, PEERS, 1, arm.endswith("-probe"), gc)
        require(row["cpu_ns"] >= previous - samples["warm"]["cpu_ns"] and row["cpu_ns"] > 0,
                "CPU delta")


def show(folder=None):
    path = folder or report.HERE
    pins, paced = base.read(path / "trials.jsonl")
    report.check(pins, paced, folder)
    rows = [json.loads(s) for s in (path / "paused.jsonl").read_text().splitlines()]
    check(rows, pins)
    compare(rows, STEPS)
    follow = [json.loads(s) for s in (path / "followup.jsonl").read_text().splitlines()]
    check(follow, pins, extra=True)
    compare([r for r in follow if r["server"] in ARMS], DIRECT)
    print("probe, order, layout, allocated MiB since warmup, collection deltas")
    for row in follow:
        if row["server"] in ARMS:
            continue
        points = row["samples"]
        start, end = points["warm"]["gc"], points["grown"]["gc"]
        print(row["server"], row["batch"], "steps" if "first" in points else "direct",
              round((end["allocated"] - start["allocated"]) / 2**20, 3),
              [b - a for a, b in zip(start["collections"], end["collections"], strict=True)])


def compare(rows, steps):
    print(sum(r["checked"] for r in rows), "GETs. Median PSS MiB and server CPU µs per pair of follow-up GETs")
    data = {(r["batch"], r["server"]): r for r in rows}
    for key in [name for name, _ in steps] + ["cpu"]:
        def cost(row):
            if key == "cpu":
                return row["cpu_ns"] / (1000 * PEERS)
            return row["samples"][key]["pss"]["Pss"] / 1024
        triples = [[cost(data[n, arm]) for arm in ARMS] for n in range(1, 7)]
        changes = [100 * (2 * c / (a + b) - 1) for a, c, b in triples]
        print(key, *(round(median(v), 3) for v in zip(*triples)), "paired %", round(median(changes), 2),
              "below both", sum(c < min(a, b) for a, c, b in triples), [round(x, 2) for x in changes])


if __name__ == "__main__":
    show(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
