"""Validate a complete GET / run before comparing matched trials."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median

from .build import ARMS
from .measure import REQUESTS, WARMUP, schedule

ARCHIVE = Path(__file__).with_name("results.jsonl")
ORDER = ("round", "lanes", "inline", "position", "arm")
COUNTS = ("server_cpu_ns", "client_cpu_ns", "rss_before_kib", "rss_after_kib", "peak_kib")
METRICS = ("seconds", "rps", "server_us", "client_us", "p50_us", "p95_us", "p99_us")
FIELDS = {*ORDER, *COUNTS, *METRICS, "warmup", "requests", "sha256", "server_cpus", "client_cpus"}


def validate(rows):
    if len(rows) not in (64, 128):
        raise ValueError("expected four or eight complete rounds")
    hashes = {}
    for i, (row, expected) in enumerate(zip(rows, schedule(len(rows) == 128), strict=True), 1):
        def check(valid, reason):
            if not valid:
                raise ValueError(f"row {i}: {reason}")

        check(isinstance(row, dict) and row.keys() == FIELDS, "failed or malformed trial")
        check(all(type(row[k]) is int for k in (*ORDER[:-1], "warmup", "requests", *COUNTS))
              and tuple(row[k] for k in ORDER) == expected, "wrong trial order or counter type")
        check(row["warmup"] == WARMUP and row["requests"] == REQUESTS, "unequal workload")
        arm, digest = row["arm"], row["sha256"]
        check(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)
              and hashes.setdefault(arm, digest) == digest, "invalid or changed library hash")
        for k in ("server_cpus", "client_cpus"):
            check(isinstance(row[k], str) and re.fullmatch("[0-9]+,[0-9]+", row[k])
                  and row[k] == rows[0][k], "invalid or changed CPU affinity")
        cpus = list(map(int, (row["server_cpus"] + "," + row["client_cpus"]).split(",")))
        check(cpus == sorted(set(cpus)), "expected four disjoint CPUs in ascending order")
        check(all(row[k] > 0 for k in COUNTS) and all(
            type(row[k]) is float and math.isfinite(row[k]) and row[k] > 0 for k in METRICS),
            "invalid measurement")
        check(row["rss_before_kib"] <= row["peak_kib"] >= row["rss_after_kib"], "impossible peak RSS")
        check(row["p50_us"] <= row["p95_us"] <= row["p99_us"], "unordered percentiles")
        for side in ("server", "client"):
            cost = row[side + "_cpu_ns"] / REQUESTS / 1000
            check(row[side + "_us"] == round(cost, 3), f"inconsistent {side} CPU")
        # Go rounds seconds and requests/s separately to six and one decimal places.
        seconds, rate = row["seconds"], row["rps"]
        check((seconds - 0.5e-6) * (rate - 0.05) <= REQUESTS <= (seconds + 0.5e-6) * (rate + 0.05),
              "inconsistent rate")
    if len(set(hashes.values())) != len(ARMS):
        raise ValueError("expected four distinct library hashes")


def report(rows):
    validate(rows)
    print("Medians per condition. Paired counts vs ordinary in the same round.")
    print("lanes inline arm      server_us/req client_us/req      rps   p99_us peak_KiB"
          " server_cpu↓       rps↑       p99↓")
    for lanes, inline in sorted({(r["lanes"], r["inline"]) for r in rows}):
        group = [r for r in rows if (r["lanes"], r["inline"]) == (lanes, inline)]
        baseline = [r for r in group if r["arm"] == "ordinary"]
        for arm in ARMS:
            trials = [r for r in group if r["arm"] == arm]
            server, client, rate, p99, peak = (median(r[k] for r in trials)
                                               for k in ("server_us", "client_us", "rps", "p99_us", "peak_kib"))
            pairs = list(zip(trials, baseline, strict=True))
            counts = (sum(x["server_cpu_ns"] < b["server_cpu_ns"] for x, b in pairs),
                      sum(x["rps"] > b["rps"] for x, b in pairs),
                      sum(x["p99_us"] < b["p99_us"] for x, b in pairs))
            wins = " ".join(f"{n:>8}/{len(pairs)}" for n in counts) if arm != "ordinary" else ""
            print(f"{lanes:5} {inline:6} {arm:8} {server:13.3f} {client:13.3f} {rate:8.1f} "
                  f"{p99:8.1f} {peak:8.0f} {wins}".rstrip())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=ARCHIVE)
    with parser.parse_args().path.open() as file:
        report([json.loads(line) for line in file])
