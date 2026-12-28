"""Compare a resumed upload with its neighbours. Never mix observer and ordinary CPU."""
import argparse
from itertools import pairwise
from pathlib import Path
import subprocess

from .. import report as parent
from ..capture import BIN, MIB, PEERS, require
from . import orders
from .capture import HERE, SECOND, SIZE, schedule

POOL = parent.ARCHIVE | {"Credit.dll": "7cd3126ba4121b6f00d64723e72f3a4e3209270c06bdc93934d6f53190d1dea1"}
COUNTERS = ("rented", "allocated", "returned", "dropped", "trimmed", "largest")


def read(path, observer, folder=None):
    import json
    pins = parent.builds(folder) if folder else (POOL if observer else parent.ARCHIVE)
    with path.open() as data:
        require(json.loads(next(data)) == pins, "builds")
        return list(map(json.loads, data))


def checkpoints(row):
    second, third = row["waves"][1:3]
    extra = row["samples"]
    return [extra["drained"], second["quiet"], extra["middle"], extra["last"],
            third["initial"], third["heads"], third["returned"]]


def pool_delta(wave):
    start, end = (wave[p]["pool"] for p in ("initial", "quiet"))
    rented, fresh, returned, dropped, trimmed = [end[k] - start[k] for k in COUNTERS[:-1]]
    require(rented == returned and 0 <= fresh <= rented and rented > 0, "rental volume")
    return rented, fresh, rented - fresh, dropped, trimmed


def pool_check(row):
    previous = dict.fromkeys(COUNTERS, 0)
    for i, wave in enumerate(row["waves"]):
        points = [wave[p] for p in parent.PHASES]
        if i == 1:
            points.insert(-1, row["samples"]["drained"])
            points.extend(row["samples"][name] for name in ("middle", "last"))
        for point in points:
            pool = point["pool"]
            require(set(pool) == set(COUNTERS) and all(type(pool[k]) is int and pool[k] >= previous[k]
                    for k in COUNTERS), "pool counters")
            require(pool["rented"] == pool["returned"] >= pool["allocated"], "unbalanced pool")
            previous = pool
        pool_delta(wave)


def check(rows, observer):
    groups = parent.check(rows, plan_for=schedule)
    for row in rows:
        samples = checkpoints(row)
        require(set(row["samples"]) == {"drained", "middle", "last"}, "extra checkpoints")
        previous = row["waves"][1]["returned"]
        for (name, free, ns), required, point, target in zip(
                row["idle"], orders.STEPS, samples, (0, 1, 5, 15, 15, 15, 15), strict=True):
            require(name == required and type(ns) is int and ns >= target * SECOND, "idle order")
            require(free == point["free"] == (0 if name == "occupied" else PEERS * SIZE), "balance")
            require(point["handlers"] == PEERS * (3 if name == "recovered" else 2), "handler count")
            require(0 < point["pss"]["Pss_Anon"] <= point["pss"]["Pss"] and point["heap"] > 0, "idle memory")
            for key in ("cpu_ns", "allocated"):
                require(type(point[key]) is int and point[key] >= previous[key], "idle counters")
            require(len(point["gc"]) == 3 and all(type(y) is int and x <= y for x, y in
                    zip(previous["gc"], point["gc"], strict=True)), "collection counts")
            previous = point
        require(row["idle"][0][2] == 0 and all(a[2] <= b[2] for a, b in pairwise(row["idle"])), "clock")
        if observer:
            pool_check(row)
        else:
            points = [g[k] for g in row["waves"] for k in parent.PHASES] + samples
            require(all("pool" not in p for p in points), "unexpected observer")
    return groups


def verify_pool(groups):
    pairs = [[wave[p]["pool"][k] for p in ("initial", "quiet") for k in COUNTERS[:3]]
             for wave in groups]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Pool.lean"],
                                     input="".join(" ".join(map(str, pair)) + "\n" for pair in pairs),
                                     text=True, timeout=60)
    require([tuple(map(int, line.split())) for line in output.splitlines()] ==
            [pool_delta(g)[:3] for g in groups], "Lean pool volumes")
    print(len(groups), "rental partitions matched Lean")


def summarize(rows, observer):
    def show(name, values):
        print(" ", name, *(round(x, 3) for x in values))

    for row in rows:
        waves = row["waves"]
        points = checkpoints(row)
        print(row["batch"], row["encoding"])
        show("time since drain ms", (mark[2] / 1e6 for mark in row["idle"]))
        show("drained / 1 / 5 / 15 s PSS MiB", (p["pss"]["Pss"] / 1024 for p in points[:4]))
        show("idle GC counts", (b - a for a, b in zip(points[0]["gc"], points[3]["gc"], strict=True)))
        if observer:
            for key, column in zip(("rented", "fresh", "reused", "dropped", "trimmed"),
                                   zip(*map(pool_delta, waves), strict=True), strict=True):
                show(key + " MiB", (x / MIB for x in column))
            show("idle drops / trims MiB", ((points[3]["pool"][k] - points[0]["pool"][k]) / MIB
                                            for k in ("dropped", "trimmed")))
        else:
            show("PSS MiB after each wave", (g["quiet"]["pss"]["Pss"] / 1024 for g in waves))
            show("allocated MiB", (parent.metrics(g)[6] for g in waves))
            show("server CPU ms", (parent.metrics(g)[7] for g in waves))
        show("refusal ms", (g["refusal_ns"] / 1e6 for g in waves))
    print("wave throttles", sum(w["cgroup"]["nr_throttled"] for row in rows for w in row["waves"]))


def report(rows, observer):
    groups = check(rows, observer)
    orders.judge(orders.render(rows))
    parent.verify(groups)
    if observer:
        verify_pool(groups)
    summarize(rows, observer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", help="fresh capture, omit for archives")
    parser.add_argument("--observer", type=Path, help="observer build folder for a fresh pool capture")
    args = parser.parse_args()
    if args.path:
        observed = args.observer is not None
        report(read(args.path, observed, args.observer or BIN), observed)
    elif args.observer:
        parser.error("specify a fresh capture with --observer")
    else:
        report(read(HERE / "trials.jsonl", False), False)
        report(read(HERE / "pool.jsonl", True), True)
