"""Check the planned matrix before comparing paired trials."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

from bench.scale.run import check_generation, historical_limit
from .run import CONTROL, ENGINES, SIZES, WAVES, WITH_HYPER, plan, quantiles


def latency_bound(row):
    # Same rank in both columns need not refer to the same client.
    # See workers/Latency.lean for the bound and one-unit rounding margin.
    def units(key):
        values = row[key]
        if any(v != round(v, 2) for v in values):
            raise ValueError("expected hundredths of microseconds")
        return [round(v * 100) for v in values]

    dispatch, exchange, elapsed = map(units, ("dispatch_us", "exchange_us", "release_us"))
    for d, e, t in zip(dispatch, exchange, elapsed, strict=True):
        if t > min(d + exchange[-1], dispatch[-1] + e) + 1:
            raise ValueError("release latency exceeds component bound")


def check(row):
    size = row["clients"]
    status = row["status"]
    if historical_limit(row):
        return
    if status not in ("ok", "warmup failed", "wave failed", "trial timeout", "process changed"):
        raise ValueError("unknown result")
    if status != "ok":
        if row.keys() - {"server", "clients", "round", "status", "pool"}:
            raise ValueError("measurements on an incomplete trial")
        return
    if row["checked"] != size * WAVES:
        raise ValueError("missing replies")
    if len(row["peak_waiters"]) != WAVES or len(row["wave_ns"]) != WAVES:
        raise ValueError("missing wave")
    if any(type(n) is not int or not 0 <= n <= size for n in row["peak_waiters"]):
        raise ValueError("invalid overlap")
    if sum(row["wave_ns"]) > row["wall_ns"]:
        raise ValueError("waves exceed elapsed time")
    for value in (row["cpu_ns"], row["wall_ns"], row["idle_kib"], row["warm_kib"],
                  row["end_kib"], *row["samples_kib"], *row["wave_ns"]):
        if type(value) is not int or value <= 0:
            raise ValueError("invalid resource or time sample")
    for name in ("dispatch_us", "write_us", "exchange_us", "release_us"):
        times = row[name]
        if (len(times) != 3 or sorted(times) != times
                or not all(math.isfinite(t) and t >= 0 for t in times)):
            raise ValueError("invalid quantiles")
    for d, w, e, r in zip(row["dispatch_us"], row["write_us"], row["exchange_us"], row["release_us"]):
        if w > e or max(d, e) > r:
            raise ValueError("inconsistent latency")
    # Each wave contributes the same number of observations. Replacing
    # every latency by its wave maximum can only increase its rank value.
    if any(t > upper for t, upper in zip(row["release_us"], quantiles(row["wave_ns"]))):
        raise ValueError("latency exceeds wave bound")
    if not any(row["peak_waiters"]) and row["exchange_us"] != row["write_us"]:
        raise ValueError("missing post-write interval")
    if row["release_us"][-1] != round(max(row["wave_ns"]) / 1000, 2):
        raise ValueError("last client missing")
    latency_bound(row)


def check_listeners(rows, engines):
    check_generation(rows)
    # Hyper was added after the switch to pooled Blood workers. A whole
    # matrix of old worker-limit entries must not qualify as a new run.
    if "Hyper" in engines and any(r["server"] == "Blood" and "pool" not in r for r in rows):
        raise ValueError("missing Blood worker pool")


def read(lines, rounds=5, engines=ENGINES, sizes=SIZES):
    rows = {}
    for expected, line in zip(plan(rounds, engines, sizes), lines, strict=True):
        row = json.loads(line)
        key = (row["round"], row["clients"], row["server"])
        if key != expected or key in rows:
            raise ValueError("trial missing, reordered or duplicated")
        check(row)
        rows[key] = row
    if not rows:
        raise ValueError("empty matrix")
    check_listeners(rows.values(), engines)
    return rows


def metrics(row):
    return (1e9 * row["checked"] / row["wall_ns"], row["cpu_ns"] / row["checked"] / 1000,
            row["release_us"][0] / 1000, row["release_us"][1] / 1000,
            row["dispatch_us"][1] / 1000, row["exchange_us"][1] / 1000,
            median(row["peak_waiters"]), row["idle_kib"] / 1024,
            max(row["warm_kib"], row["end_kib"], *row["samples_kib"]) / 1024, row["end_kib"] / 1024)


def report(rows, rounds, engines=ENGINES, sizes=SIZES):
    failed = False
    print("clients server rps cpu-us release-p50-ms release-p99-ms dispatch-p99-ms "
          "exchange-p99-ms waiters PSS-MiB-idle sampled-peak end full-waves max-waiters no-interior-samples")
    for size in sizes:
        for server in engines:
            trials = [rows[i, size, server] for i in range(1, rounds + 1)]
            incomplete = [(t["round"], t["status"]) for t in trials if t["status"] != "ok"]
            if incomplete:
                print(size, server, incomplete)
                failed |= any(s != "worker limit" for _, s in incomplete)
                continue
            columns = zip(*(metrics(t) for t in trials))
            peaks = [n for t in trials for n in t["peak_waiters"]]
            print(size, server, *(round(median(col), 2) for col in columns),
                  peaks.count(size), max(peaks), sum(not t["samples_kib"] for t in trials))
            if server == CONTROL and "nginx x4" in engines:
                base = [rows[i, size, "nginx x4"] for i in range(1, rounds + 1)]
                if all(t["status"] == "ok" for t in base):
                    for title, index in (("rps", 0), ("cpu", 1), ("release-p99", 3)):
                        ratios = [round(metrics(a)[index] / metrics(b)[index], 3)
                                  for a, b in zip(trials, base)]
                        print("  repeat / original", title, ratios)
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--with-hyper", action="store_true")
    args = parser.parse_args()
    engines = WITH_HYPER if args.with_hyper else ENGINES
    with args.input.open() as stream:
        raise SystemExit(report(read(stream, args.rounds, engines), args.rounds, engines))
