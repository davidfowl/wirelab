"""Compare two launches of each plain Blood example per round. Capture JSONL on stdout."""
import argparse
from itertools import groupby
import json
from math import isfinite
import os
from pathlib import Path
import re
from statistics import median
import sys
from time import monotonic_ns

from ...slow_replies.dispatch.report import read, require
from ..report import metrics
from ..run import COUNT, PAUSE, PEERS, PIECES, PORT, SAMPLES, WARM, digest, fragmented, prompt, schedule, server

PINS = {"copy": "ca6b5db4df0349bc23e8b6a5c6ad7df3b371d2d7",
        "cursor": "c8841819cf5723a1da13e99d7b4c9bfe8bc765c9"}
COMPACT = dict(PINS, cursor="2d4296ba173ebc8ecf1f83ca4edc7dce39786c8b")
SHORT = dict(PINS, cursor="5dbb1eda78c300430cb7cc9b554ce454d6344f8e")
DESIGNS = {"wide": PINS, "compact": COMPACT, "short": SHORT}
ARMS = ("copy", "cursor", "repeat", "cursorRepeat")
BUILD = dict(zip(ARMS, ("copy", "cursor", "copy", "cursor"), strict=True))
PLACEMENT = {"shared": ([0, 1], [0, 1]), "apart": ([0], [1])}
TARGET = 10**9


def parse(parser):
    parser.add_argument("--design", choices=DESIGNS, default="wide")
    args = parser.parse_args()
    args.pins = DESIGNS[args.design]
    args.bundled = None if args.design == "wide" else Path(__file__).with_name(args.design)
    return args


def cases():
    # Balanced positions and adjacent pairs within each workload. Alternate
    # which workload goes first to avoid putting all prompt launches last.
    for number, group in groupby(schedule(ARMS), key=lambda pair: pair[0]):
        order = list(group)
        for case in (("fragments", "prompt") if number % 2 else ("prompt", "fragments")):
            for _, arm in order:
                yield number, case, arm


def trial(root, placement, number, case, arm, pins):
    # run.trial prints its own historical pin. Reuse the checked workloads
    # directly so both source revisions and both affinity masks are explicit.
    build = BUILD[arm]
    binary = root / "plain" / build
    load = root / "load"
    command = [str(binary), str(PORT)]
    if placement == "apart":
        command[:0] = ["taskset", "-c", "1"]
    row = dict(pin=pins[build], binary=digest(binary), case=case, round=number, arm=arm,
               cpus=sorted(os.sched_getaffinity(0)), begin=monotonic_ns())
    with server(command, PORT) as proc:
        row["server_cpus"] = sorted(os.sched_getaffinity(proc.pid))
        require((row["cpus"], row["server_cpus"]) == PLACEMENT[placement], "placement")
        if case == "prompt":
            client = digest(load)
            row.update(prompt(proc.pid, load), warmup=WARM)
            require(row["load"] == client, "loader changed")
        else:
            row.update(fragmented(proc.pid))
        require(proc.poll() is None, "server exited")
    require(row["binary"] == digest(binary), "binary changed")
    row["finish"] = monotonic_ns()
    print(json.dumps(row, separators=(",", ":")), flush=True)
    return any(probe >= TARGET for _, probe, _ in row.get("periods", []))


def archive(root=None):
    directory = root or Path(__file__).parent

    def series(name):
        path = directory / f"{name}.jsonl"
        return read(path if root and path.is_file() else path.with_suffix(".jsonl.gz"))

    return {name: series(name) for name in PLACEMENT}


def check(data, pins=PINS):
    builds, windows = {}, []

    def identity(name, value):
        require(re.fullmatch("[0-9a-f]{64}", value) and builds.setdefault(name, value) == value,
                "binary identity")

    def positive(*values):
        return all(type(v) is int and v > 0 for v in values)

    require(data.keys() == PLACEMENT.keys(), "placements")
    for name, masks in PLACEMENT.items():
        rows = data[name]
        require([(r["round"], r["case"], r["arm"]) for r in rows] == list(cases()), "order")
        previous = 0
        for r in rows:
            key = BUILD[r["arm"]]
            require(r["pin"] == pins[key], "source revision")
            identity(key, r["binary"])
            require((r["cpus"], r["server_cpus"]) == masks, "placement")
            require(positive(r["begin"], r["finish"], r["round"]) and
                    previous < r["begin"] < r["finish"], "launch")
            previous = r["finish"]
            windows.append((r["begin"], r["finish"]))
            elapsed = r["finish"] - r["begin"]
            require(positive(r["cpu_ns"]), "server CPU")
            if r["case"] == "prompt":
                identity("load", r["load"])
                require(r["warmup"] == WARM and r["requests"] == COUNT and
                        type(r["dials"]) is int and 0 <= r["dials"] <= COUNT, "GET count")
                require(0 < r["p50_us"] <= r["p99_us"] and isfinite(r["p99_us"]) and
                        positive(r["wall_ns"], r["end_kib"]) and r["wall_ns"] <= elapsed, "prompt cost")
            else:
                require(r["peers"] == PEERS and r["bytes"] == sum(map(len, PIECES)) and
                        r["replies"] == 2*PEERS + len(PIECES), "paired replies")
                require(len(r["pss_kib"]) == len(SAMPLES)+2 and positive(*r["pss_kib"], r["partial_ns"])
                        and r["partial_ns"] <= r["cpu_ns"], "samples")
                periods = r["periods"]
                require(len(periods) == len(PIECES), "periods")
                for send, probe, pause in periods:
                    require(positive(send, probe, pause) and probe < TARGET and pause >= PAUSE*10**9, "probe")
                require(sum(map(sum, periods)) <= elapsed, "periods")
    require(len(set(builds.values())) == 3, "distinct builds")
    windows.sort()
    require(all(a[1] < b[0] for a, b in zip(windows, windows[1:])), "parallel launches")


def report(data, pins=PINS):
    check(data, pins)
    for name, rows in data.items():
        for case in ("fragments", "prompt"):
            groups = {arm: [metrics(r) for r in rows if r["case"] == case and r["arm"] == arm]
                      for arm in ARMS}
            for arm, launches in groups.items():
                values = {k: round(median(v[k] for v in launches), 3) for k in launches[0]}
                print(name, case, arm, "medians", values)
            if case == "fragments":
                for arm in ARMS:
                    periods = [p for r in rows if r["case"] == case and r["arm"] == arm
                               for p in r["periods"]]
                    send, probe, pause = map(max, zip(*periods))
                    print(arm, "separate maxima in ms (fan-out, probe, wake overrun)",
                          send / 1e6, probe / 1e6, (pause - PAUSE*1e9) / 1e6)
            # Show each repeat separately and require agreement for a round win.
            pairs = list(zip(groups["copy"], groups["repeat"], groups["cursor"],
                             groups["cursorRepeat"], strict=True))
            print("wins/losses vs both copies (cursor, cursorRepeat, both)")
            for key in groups["copy"][0]:
                sign = -1 if key == "rate" else 1
                wins, losses = [], []
                for x, y, a, b in pairs:
                    best, worst = sorted((sign*x[key], sign*y[key]))
                    wins.append((sign*a[key] < best, sign*b[key] < best))
                    losses.append((sign*a[key] > worst, sign*b[key] > worst))
                delta = median(100*((a[key]+b[key])/(x[key]+y[key])-1) for x, y, a, b in pairs)
                print(key, [(sum(map(f, wins)), sum(map(f, losses)))
                            for f in (lambda pair: pair[0], lambda pair: pair[1], all)],
                      "median paired change %", round(delta, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report", action="store_true", help="read JSONL or JSONL.gz under ROOT, default to bundled first run")
    mode.add_argument("--apart", action="store_true", help="run caller on CPU 0, server on CPU 1")
    args = parse(parser)
    if args.report:
        report(archive(args.root or args.bundled), args.pins)
    else:
        if not __debug__ or args.root is None:
            parser.error("capture needs ROOT and assertions enabled")
        placement = "apart" if args.apart else "shared"
        os.sched_setaffinity(0, PLACEMENT[placement][0])
        missed = [c for c in cases() if trial(args.root.resolve(), placement, *c, args.pins)]
        if missed:
            sys.exit(f"missed one-second probe deadline in {missed}")
