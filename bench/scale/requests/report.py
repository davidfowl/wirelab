"""Validate the complete store comparison before aggregating any timings."""
import argparse
import gzip
import json
from pathlib import Path
from statistics import median

from bench.scale.active.run import CONTROL, ENGINES, WITH_HYPER, plan, quantiles
from .run import CASES


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(row):
    mode, size, count = CASES[row["case"]]
    if row["status"] != "ok":
        require(row["status"] in {"warmup failed", "operation failed", "timeout", "incomplete"},
                "unknown outcome")
        require(not {"samples", "wall_ns", "cpu_ns"}.intersection(row), "timed incomplete trial")
        return
    for key in ("before_kib", "warm_kib", "end_kib", "wall_ns", "cpu_ns"):
        require(type(row[key]) is int and row[key] > 0, "invalid time or memory sample")
    require(all(type(n) is int and n > 0 for n in row["sampled_kib"]), "invalid PSS")
    require(len(row["samples"]) == count, "incomplete operations")
    elapsed = 0
    for s in row["samples"]:
        require(set(s) == {"get", "put", "dial", "total"}, "unknown phase")
        require(all(type(n) is int and n >= 0 for n in s.values()), "invalid clock")
        require((s["dial"] > 0) == (mode == "churn"), "unexpected connection setup")
        require((s["put"] > 0) == (size > 0), "unexpected or missing PUT")
        require(s["get"] > 0 and s["total"] == s["dial"] + s["put"] + s["get"],
                "phase timings disagree")
        elapsed += s["total"]
    require(elapsed <= row["wall_ns"], "operations exceed elapsed time")


def read(lines, rounds=5, cases=CASES, servers=ENGINES):
    rows = {}
    for expected, line in zip(plan(rounds, servers, cases), lines, strict=True):
        row = json.loads(line)
        key = row["round"], row["case"], row["server"]
        require(key == expected and key not in rows, "missing, duplicated or reordered trial")
        check(row)
        rows[key] = row
    require(rows, "empty matrix")
    return rows


def metrics(row):
    samples = row["samples"]
    n = len(samples)
    messages = n * (2 if CASES[row["case"]][1] else 1)
    peak = max(row["warm_kib"], row["end_kib"], *row["sampled_kib"])
    timings = {phase: quantiles([s[phase] for s in samples]) for phase in ("dial", "put", "get", "total")}
    return dict(rps=messages*1e9/row["wall_ns"], cpu_us=row["cpu_ns"]/1000/messages,
                p50=timings["total"][0], p99=timings["total"][1],
                dial=timings["dial"][0], put=timings["put"][0], get=timings["get"][0],
                before=row["before_kib"]/1024, peak=peak/1024, end=row["end_kib"]/1024)


def medians(trials):
    measurements = [metrics(row) for row in trials]
    return {key: median(m[key] for m in measurements) for key in measurements[0]}


def report(rows, rounds, engines=ENGINES):
    failed = False
    for case in CASES:
        print(case, "server replies/s CPU-us/reply op-p50-us op-p99-us dial-p50-us PUT-p50-us "
              "GET-p50-us PSS-MiB-before sampled-peak end no-interior-sample")
        for name in engines:
            trials = [rows[n, case, name] for n in range(1, rounds+1)]
            misses = [(r["round"], r["status"]) for r in trials if r["status"] != "ok"]
            if misses:
                print(name, misses)
                failed = True
                continue
            print(name, *(round(n, 2) for n in medians(trials).values()),
                  sum(not row["sampled_kib"] for row in trials))
            if name == CONTROL:
                base = [rows[n, case, "nginx x4"] for n in range(1, rounds+1)]
                if all(r["status"] == "ok" for r in base):
                    print("  CPU repeat / original", [round(metrics(a)["cpu_us"]/metrics(b)["cpu_us"], 3)
                                                     for a, b in zip(trials, base)])
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--with-hyper", action="store_true")
    args = parser.parse_args()
    engines = WITH_HYPER if args.with_hyper else ENGINES
    opener = gzip.open if args.input.suffix == ".gz" else open
    with opener(args.input, "rt") as data:
        raise SystemExit(report(read(data, args.rounds, servers=engines), args.rounds, engines))
