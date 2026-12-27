"""Replay socket controls, both orders, scheduler accounting and CPU gates."""
from collections import defaultdict
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from bench.csharp.jit_quiet.report import verify
from bench.csharp.stack_pair.control import expected
from bench.csharp.stack_pair.report import RULE, gates
from bench.scale.copy_path import report as scale
from bench.scale.copy_path.report import require
from . import bdn
from .build import ARMS, HERE
from .run import CASES, SHAPES, plan


def controls(lines):
    checks, libraries = {}, {}
    for line in lines[:7]:
        row = json.loads(line)
        name, driver = row["arm"], row["driver"]
        require((name, driver) not in checks, "duplicate control")
        require(re.fullmatch("[0-9a-f]{64}", row["sha256"]) and
                libraries.setdefault(name, row["sha256"]) == row["sha256"], "control hash")
        checks[name, driver] = row["exit"], row["output"]
    require(len(set(libraries.values())) == len(ARMS), "distinct controls")
    for arm in ARMS[:-1]:
        require(checks[arm, "check"] == (0, ["scalar checks passed"]) and
                checks[arm, "pair"] == (0, expected("stock")) and
                f"{arm} passed suffix, pipelines, links, replacement and lengths" in lines[7:], "control")
    require(checks["repeat", "check"] == (42, ["wrong bytes"]), "missed repeated byte")
    return libraries


def validate(rows, libraries):
    table = defaultdict(list)
    common = scale.read("trials.jsonl")[0]["hashes"]
    pins = rows[0]["hashes"]
    require(set(pins) == {"stock", "scalar", "Store.dll", "Store.deps.json", "Store.runtimeconfig.json",
                          "client", "nginx"} and all(re.fullmatch("[0-9a-f]{64}", h) for h in pins.values()),
            "artifact list")
    for key in ("client", "nginx", "Store.runtimeconfig.json"):
        require(pins[key] == common[key], "scale reference")
    for arm in ("stock", "scalar"):
        require(pins[arm] == libraries[arm], "untested library")
    config = scale.configs()["on"]
    seen = set()
    for key, row in zip(plan(), rows, strict=True):
        trial, shape, arm = key
        net = arm != "nginx"
        require((row["trial"], row["shape"], row["arm"]) == key, "launch order")
        require(row["hashes"] == pins and row["config"] == (None if net else config), "build drift")
        _, peers, warm, count = CASES[shape]
        require(row["warm"] == warm and row["requests"] == count, "request count")
        require(row["watch"] >= 2 if net else row["watch"] == 0, "watch threads")
        quota, dials = 100 if net else 1000, row["dials"]
        # Each of the open sockets can carry up to quota - 1 previous requests.
        require(type(dials) is int and 0 <= dials <= count and
                abs(quota * dials - count) <= peers * (quota - 1), "connection churn")
        for side in ("server", "client"):
            scale.scheduler(row[side])
        wall = row["wall_ns"]
        stamp = wall, row["server"]["cpu_ns"], row["client"]["cpu_ns"]
        require(stamp not in seen and 0 < row["p50_us"] <= row["p99_us"] <= wall / 1000, "timing")
        seen.add(stamp)
        require(len(row["pss_kib"]) >= 2 and min(row["pss_kib"]) > 0, "memory")
        table[key].append(row)
    return table


def summarize(row):
    cpu, client, n = row["server"], row["client"], row["requests"]
    clocks = [cpu["cpu_ns"], client["cpu_ns"], sum(client["wait_ns"].values()), sum(cpu["wait_ns"].values())]
    return [*(t / n / 1000 for t in clocks), n * 1e9 / row["wall_ns"], row["p99_us"],
            max(row["pss_kib"]) / 1024, row["dials"]]


def micro(rows, libraries):
    driver = rows[0]["driver"]
    require(re.fullmatch("[0-9a-f]{64}", driver), "BenchmarkDotNet assembly")
    schedule = ((i, arm, size) for i, arm in enumerate(bdn.ORDER, 1) for size in (83, 4096))
    for (i, arm, size), row in zip(schedule, rows, strict=True):
        require((row["launch"], row["arm"], row["size"]) == (i, arm, size) and
                row["driver"] == driver and row["library"] == libraries[arm], "benchmark identity")
        require(row["operations"] == bdn.OPERATIONS and len(row["ns"]) == 5 and row["allocated"] >= 0 and
                all(math.isfinite(t) and t > 0 for t in row["ns"]), "benchmark counts")


def report(folder):
    rows = list(map(json.loads, (folder / "trials.jsonl").read_text().splitlines()))
    libraries = controls((folder / "controls.txt").read_text().splitlines())
    table = validate(rows, libraries)
    timings = list(map(json.loads, (folder / "bdn.jsonl").read_text().splitlines()))
    micro(timings, libraries)
    for b in timings:
        print(b["launch"], b["arm"], b["size"], round(median(b["ns"]) / b["operations"], 1),
              "ns/op", b["allocated"], "B/op")
    print("warmups", sum(r["warm"] for r in rows), "measured", sum(r["requests"] for r in rows))
    print("shape arm server_us client_us client_wait_us server_wait_us GET/s p99_us sampled_peak_PSS_MiB redials")
    cases = []
    for shape in SHAPES:
        for arm in ("stock", "scalar", "nginx"):
            data = [summarize(r) for t in (1, 2) for r in table[t, shape, arm]]
            print(shape, arm, *(round(median(values), 2) for values in zip(*data, strict=True)))
        for trial in (1, 2):
            def cpu(arm):
                return [r["server"]["cpu_ns"] for r in table[trial, shape, arm]]
            for arm in ("stock", "nginx"):
                left, right = cpu("scalar"), cpu(arm)
                cases.append((left + right, gates(left, right)))
                print(shape, trial, "scalar vs", arm, "pass", cases[-1][1],
                      "lower pairs", sum(x < y for x, y in zip(left, right, strict=True)))
    verify(RULE, cases)
    print(sum(ok for _, ok in cases), "of", len(cases), "passed. All decisions matched Lean.")


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
