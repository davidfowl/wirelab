"""Validate the measured builds and report paired effects separately per runtime."""
import json
import math
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from . import capture
from .... import run
from ....report import require

HERE = Path(__file__).parent


def calibration(root):
    record = json.loads((root / "calibration.json").read_text())
    solo, pair = record["solo"], record["pair"]
    require(len(solo["tasks"]) == 1 and len(pair["tasks"]) == 2, "calibration size")
    baseline = solo["tasks"][0]["wait_ns"] / solo["wall_ns"]
    require(record["passed"] and all(t["slices"] > 0 and t["wait_ns"] / pair["wall_ns"] >= baseline + .10
                                     for t in pair["tasks"]), "no independent queueing signal")


def clock(sample):
    def positive(n):
        return type(n) is int and n >= 0
    require(positive(sample["cpu_ns"]) and sample["cpu_ns"] > 0, "process CPU")
    require(all(positive(sample[k]) for k in ("matched", "lost", "added", "renamed"))
            and sample["matched"] > 0, "thread coverage")
    groups = sample["groups_ns"]
    for field in ("groups_ns", "slices", "wait_ns"):
        require(sample[field].keys() == groups.keys() and all(map(positive, sample[field].values())),
                "thread clocks")
    # The task snapshots bracket the process-clock interval. Threads can also
    # start and exit within the interval. Do not force the residual to zero.
    require(groups and type(sample["residual_ns"]) is int and
            sample["cpu_ns"] == sum(groups.values()) + sample["residual_ns"], "CPU accounting")


def validate(header, rows):
    pins = header["builds"]
    keys = {"close/load"}
    with (HERE.parent / "heap.jsonl").open() as stream:
        previous = json.loads(next(stream))
    for arm, old in (("stock", "stock"), ("scoped", "clear")):
        keys.add(arm + "/Store")
        keys.update(f"{arm}/jit/{name}" for name in capture.JIT)
        require(pins[arm + "/jit/Http11.dll"] == previous[old + "/host/Http11.dll"], "handoff library")
    require(set(pins) == keys and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "builds")
    require(pins["stock/Store"] != pins["scoped/Store"] and
            all(pins["stock/jit/" + name] == pins["scoped/jit/" + name]
                for name in ("Store.dll", "Store.runtimeconfig.json")), "host controls")
    require(re.fullmatch(r"(max|[1-9][0-9]*) [1-9][0-9]*", header["cpu_max"]), "cgroup quota")
    require(len(rows) == 36, "incomplete series")
    for r, case in zip(rows, capture.schedule(), strict=True):
        batch, engine, arm = case
        require(type(r["batch"]) is int and (r["batch"], r["engine"], r["arm"]) == case, "order")
        binary = ("scoped" if arm == "scoped" else "stock") + ("/Store" if engine == "aot" else "/jit/Store.dll")
        require(r["binary"] == binary, "wrong executable")
        require(r["server_cpus"] == [0, 1, 2, 3] and r["client_cpus"] == [4], "affinity")
        require((r["slots"], r["peers"], r["warmup"], r["checked"], r["redials"]) ==
                (1024, 4, 10000, 20000, 20000), "workload")
        run.check(r["sockets"], 4)
        run.check(r["empty"], 0)
        require(all(type(r[k]) is int and r[k] > 0 for k in
                    ("pss", "drained_pss", "wall_ns", "elapsed_ns", "quiet_ns"))
                and r["quiet_ns"] >= 250_000_000 and r["elapsed_ns"] >= r["wall_ns"]
                and 0 < r["p50_us"] <= r["p99_us"] < math.inf, "latency or memory")
        for actor in ("server", "client"):
            clock(r[actor])
        require(set(r["cgroup"]) == {"nr_periods", "nr_throttled", "throttled_usec"}
                and all(type(n) is int and n >= 0 for n in r["cgroup"].values()), "cgroup counters")


def recovery(root, pins):
    manifest = json.loads((root / "native.json").read_text())
    require(set(manifest) == {"stock", "scoped", "missing filter"} and
            all(len({m[k] for m in manifest.values()}) == 3 for k in ("Control", "Http11.dll")),
            "three native controls")
    for arm in ("stock", "scoped"):
        require(manifest[arm]["Store"] == pins[arm + "/Store"] and
                manifest[arm]["Http11.dll"] == pins[arm + "/jit/Http11.dll"], "native library input")
    trace = root / "native.trace"
    lines = trace.read_text().splitlines()
    require([line.split()[-1] for line in lines if line.startswith("-- Control sha256 ")] ==
            [manifest[k]["Control"] for k in ("stock", "scoped", "missing filter")], "control binaries")
    require([line for line in lines if line.startswith("trace ")] ==
            ['trace "stock"', 'trace "scoped"', 'trace "missing filter"'], "trace order")
    # Vigil honors expectations in the trace. Independently pin the scenario
    # and verdicts so editing an expectation cannot excuse a new failure.
    require([line for line in lines if line.startswith("  from ")] ==
            ["  from scenario 1 seed 0"] * 3, "recovery scenario")
    require([line for line in lines if line.startswith("  expect ")] ==
            ["  expect holds", "  expect holds", "  expect violates classified"], "recovery expectations")
    subprocess.run(["vigil/bin/vigil", "judge", "vigil/models/accept_retry.vigil", trace, "--unit", "ms"],
                   check=True, timeout=60)


def measures(r):
    unit = r["checked"] * 1000
    return (r["server"]["cpu_ns"] / unit, r["client"]["cpu_ns"] / unit,
            r["checked"] * 1e9 / r["wall_ns"], r["p50_us"], r["p99_us"],
            r["pss"] / 1024, r["drained_pss"] / 1024,
            *(sum(r[k]["wait_ns"].values()) / unit for k in ("server", "client")))


def summarize(rows):
    print(sum(r["checked"] for r in rows), "measured,", sum(r["checked"] + r["warmup"] for r in rows), "total GETs")
    for engine in capture.ENGINES:
        trials = [r for r in rows if r["engine"] == engine]
        print("max outer / driver gap %", round(max(100 * (r["elapsed_ns"] / r["wall_ns"] - 1)
                                                  for r in trials), 3))
        print(engine, "stock / scoped / repeat, paired median %, wins vs both, max stock spread %")
        arms = [[measures(r) for r in trials if r["arm"] == a] for a in capture.ARMS]
        for i, name in enumerate(("server us/GET", "client us/GET", "GET/s", "p50 us", "p99 us",
                                  "PSS MiB", "drained MiB", "server wait us/GET", "client wait us/GET")):
            cols = [[point[i] for point in arm] for arm in arms]
            triples = list(zip(*cols, strict=True))
            wins = sum((b > max(a, c) if name == "GET/s" else b < min(a, c)) for a, b, c in triples)
            if any(a + c == 0 for a, b, c in triples):
                print(name, *(median(col) for col in cols), "pair has zero baseline")
                continue
            changes = [200 * b / (a + c) - 100 for a, b, c in triples]
            spread = max(200 * abs(a - c) / (a + c) for a, b, c in triples)
            print(name, *(round(median(col), 2) for col in cols), round(median(changes), 2),
                  wins, round(spread, 2), "rounds", *(round(v, 2) for v in changes))
        print("windows throttled", sum(r["cgroup"]["nr_throttled"] > 0 for r in trials))
        for k in ("server", "client"):
            print(k, "added/lost/renamed", *(sum(r[k][f] for r in trials) for f in ("added", "lost", "renamed")),
                  "max absolute CPU residual %", round(max(100 * abs(r[k]["residual_ns"]) / r[k]["cpu_ns"]
                                                          for r in trials), 2))


def read(root):
    with (root / "trials.jsonl").open() as stream:
        header = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    validate(header, rows)
    if root != HERE:
        require(header["builds"] == capture.pins(root), "changed build")
    return header, rows


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    header, data = read(root)
    calibration(root)
    recovery(root, header["builds"])
    print("cpu.max", header["cpu_max"])
    summarize(data)
