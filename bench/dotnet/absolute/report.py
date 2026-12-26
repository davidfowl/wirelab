"""Replay the untrimmed BenchmarkDotNet results and eight paired CPU runs."""
from fractions import Fraction
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

CASES = ("links", "absolute", "escaped", "long-target")
BUILDS = ("stock", "span")


def validate_builds(builds):
    if set(builds) != set(BUILDS):
        raise ValueError("expected stock and span")
    for build in builds.values():
        for key in ("driver", "library"):
            if not re.fullmatch("[0-9a-fA-F]{64}", build[key]):
                raise ValueError(f"invalid {key} SHA-256")
    stock, span = (builds[b] for b in BUILDS)
    if (stock["driver"].lower() != span["driver"].lower() or
            stock["library"].lower() == span["library"].lower()):
        raise ValueError("expected one driver and two different libraries")


def indexed(rows, key, expected):
    cases = {key(row): row for row in rows}
    if len(rows) != len(expected) or set(cases) != set(expected):
        raise ValueError("expected each workload exactly once")
    return cases


def benchmark(path, expected=CASES):
    rows = json.loads(path.read_text())["Benchmarks"]
    cases = indexed(rows, lambda row: row["Parameters"].removeprefix("Workload="), expected)
    result = {}
    for name, case in cases.items():
        allocated = case["Memory"]["BytesAllocatedPerOperation"]
        if (case["Method"] != "ServeConnection" or case["Parameters"] != f"Workload={name}"
                or type(allocated) is not int or allocated < 0):
            raise ValueError(f"invalid benchmark in {path} for {name}")
        actual = [m for m in case["Measurements"]
                  if m["IterationMode"] == "Workload" and m["IterationStage"] == "Actual"]
        if sorted(m["IterationIndex"] for m in actual) != [1, 2, 3, 4, 5]:
            raise ValueError(f"expected five workload iterations for {name}")
        times = []
        for m in actual:
            ns, count = m["Nanoseconds"], m["Operations"]
            if (type(ns) not in (int, float) or not math.isfinite(ns) or ns <= 0
                    or type(count) is not int or count <= 0):
                raise ValueError(f"invalid measurement for {name}")
            times.append(ns / count / 1000)
        result[name] = allocated, median(times)
    return result


def processes(path, expected=CASES):
    data = {}
    order = ((p, b) for p in range(1, 9) for b in (BUILDS if p % 2 else BUILDS[::-1]))
    with path.open() as source:
        for key, row in zip(order, map(json.loads, source), strict=True):
            if type(row["pair"]) is not int or (row["pair"], row["build"]) != key:
                raise ValueError(f"unexpected process order at {key}")
            data[key] = indexed(row["samples"], lambda s: s["name"], expected)
            for s in data[key].values():
                if (type(s["count"]) is not int or s["count"] != 16384 or
                        any(type(s[k]) is not int or s[k] <= 0
                        for k in ("cpuTicks", "elapsedTicks", "bytes", "peakBytes"))):
                    raise ValueError(f"invalid process counters at {key}")
    return data


def report(folder, cases=CASES):
    validate_builds(json.loads((folder / "builds.json").read_text()))
    order = ("stock", "span", "span", "stock")
    launches = [benchmark(folder / f"{i}-{b}.json", cases) for i, b in enumerate(order, 1)]
    data = processes(folder / "CPU.jsonl", cases)
    print("BDN B/op and raw median us/op |", *order)
    for name in cases:
        print(name, *(f"{r[name][0]}/{r[name][1]:.3f}" for r in launches))

    print("Median paired change, span vs stock | CPU | elapsed | slower on both | thread B/op stock/span")
    for name in cases:
        pairs = [(data[p, "stock"][name], data[p, "span"][name]) for p in range(1, 9)]
        cpu, wall = (median(Fraction(b[k] - a[k], a[k]) for a, b in pairs)
                     for k in ("cpuTicks", "elapsedTicks"))
        slower = sum(b["cpuTicks"] > a["cpuTicks"] and b["elapsedTicks"] > a["elapsedTicks"]
                     for a, b in pairs)
        flag = slower >= 7 and min(cpu, wall) > Fraction(5, 100)
        alloc = [median(s["bytes"] / s["count"] for s in arm) for arm in zip(*pairs)]
        print(name, f"{float(cpu):+.1%} {float(wall):+.1%} {slower}/8 {alloc[0]:.2f}/{alloc[1]:.2f}",
              "investigate" if flag else "")
    for build in BUILDS:
        peaks = [max(s["peakBytes"] for s in data[p, build].values()) for p in range(1, 9)]
        print(build, "median process peak MiB", round(median(peaks) / 2**20, 2))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results")
