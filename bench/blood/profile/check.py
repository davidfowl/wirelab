"""Validate all three series offline and reproduce the comparison tables."""
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from .run import CASES, CASES_TO_TRACE, ENGINES, NGINX, plan
from .sample import FREQUENCY
from .stacks import FAMILIES

HERE = Path(__file__).parent


def require(ok, context):
    if not ok:
        raise ValueError(context)


def validate_batch(row, key, case):
    require(type(row["trial"]) is int and type(row["requests"]) is int
            and row["requests"] == CASES[case][-1] and type(row["dials"]) is int
            and 0 <= row["dials"] <= row["requests"], key)


def validate_timing(row, key, common, processes):
    windows = {"cpu_ns", "outer_ns", "user_ticks", "system_ticks", "hz", "processes",
               "run_ns", "wait_ns", "slices", "matched", "added", "lost", "renamed",
               "residual_ns", "warm_kib", "end_kib", "wall_ns"}
    require(row.keys() == common | windows | {"p50_us", "p99_us"}, key)
    require(all(type(row[k]) is int and (k == "residual_ns" or row[k] >= 0) for k in windows)
            and row["outer_ns"] >= row["cpu_ns"] > 0
            and row["cpu_ns"] - row["run_ns"] == row["residual_ns"]
            and row["processes"] == processes
            and row["matched"] + row["renamed"] >= row["processes"]
            and min(row[k] for k in ("wall_ns", "warm_kib", "end_kib", "hz", "run_ns", "slices")) > 0
            and 0 < row["p50_us"] <= row["p99_us"] and math.isfinite(row["p99_us"]), key)
    # User and system each lose less than one tick per process to
    # rounding. Allow work in the non-atomic margins on either side.
    ticks = row["user_ticks"] + row["system_ticks"]
    tolerance = 2 * row["processes"]
    require((ticks - tolerance) * 10**9 <= row["outer_ns"] * row["hz"]
            and row["cpu_ns"] * row["hz"] <= (ticks + tolerance) * 10**9, key)


def validate(rows, profile):
    artifacts = rows[0]
    keys = {"load", "nginx", "blood"} | ({"libprofiler", "pprof"} if profile else {"rattle"})
    require(keys == artifacts.keys() and all(re.fullmatch("[0-9a-f]{64}", v) for v in artifacts.values()),
            "artifact manifest")
    common = {"trial", "case", "engine", "requests", "dials"}
    for row, key in zip(rows[1:], plan(profile), strict=True):
        _, case, engine = key
        require((row["trial"], row["case"], row["engine"]) == key, key)
        validate_batch(row, key, case)
        if profile:
            require(row.keys() == common | {"workers", "frequency", "samples", "groups"}, key)
            groups = row["groups"]
            workers = row["workers"]
            require(len(workers) == (4 if engine == NGINX else 1)
                    and all(type(v) is int and v >= 0 for v in workers)
                    and sum(workers) == row["samples"]
                    and row["frequency"] == FREQUENCY and groups.keys() == FAMILIES.keys()
                    and all(type(v) is int and v >= 0 for v in groups.values())
                    and type(row["samples"]) is int and sum(groups.values()) == row["samples"] > 0, key)
            continue
        validate_timing(row, key, common, 5 if engine == NGINX else 1)


def read(folder, filename):
    profile = filename == "samples.jsonl"
    path = folder / filename
    data = [json.loads(line) for line in path.read_text().splitlines()]
    validate(data, profile)
    return data


def timing(timed):
    print("Case / engine | CPU, user, system, runnable wait (us/GET) | GET/s | p50, p99 us | warm, end KiB | dials")
    for case in CASES_TO_TRACE:
        cpus, tails = {}, {}
        for engine in ENGINES:
            runs = [r for r in timed[1:] if r["case"] == case and r["engine"] == engine]
            tails[engine] = [r["p99_us"] for r in runs]
            cpus[engine] = [r["cpu_ns"] / r["requests"] / 1000 for r in runs]
            split = [median(r[k] * 1e6 / r["hz"] / r["requests"] for r in runs)
                     for k in ("user_ticks", "system_ticks")]
            wait = median(r["wait_ns"] / r["requests"] / 1000 for r in runs)
            rate = median(r["requests"] * 1e9 / r["wall_ns"] for r in runs)
            stats = [median(r[k] for r in runs) for k in ("p50_us", "p99_us", "warm_kib", "end_kib", "dials")]
            print(case, engine, *(round(v, 2) for v in [median(cpus[engine]), *split, wait]), round(rate), *stats)
        for engine in ("Rattle", NGINX):
            ratios = [a / b for a, b in zip(cpus["Blood"], cpus[engine], strict=True)]
            lower = sum(a < b for a, b in zip(tails["Blood"], tails[engine], strict=True))
            print("Blood /", engine, "paired", *(round(r, 3) for r in ratios), "median", round(median(ratios), 3),
                  "lower CPU", sum(r < 1 for r in ratios), "lower p99", lower)


def report(folder):
    first = read(folder, "windows.jsonl")
    repeat = read(folder, "repeat.jsonl")
    sampled = read(folder, "samples.jsonl")
    for name in ("nginx", "load"):
        require(first[0][name] == repeat[0][name] == sampled[0][name], name)
    require(first[0]["rattle"] == repeat[0]["rattle"], "rattle")
    for label, rows in (("Initial", first), ("Repeat", repeat)):
        print(label)
        timing(rows)
    print("Case / engine | samples |", *FAMILIES)
    for case in CASES_TO_TRACE:
        for engine in ("Blood", NGINX):
            rows = [r for r in sampled[1:] if r["case"] == case and r["engine"] == engine]
            counts = [sum(r["groups"][name] for r in rows) for name in FAMILIES]
            print(case, engine, sum(counts), *counts)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
