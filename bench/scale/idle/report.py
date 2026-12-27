"""Reconcile each idle window and every expected response before taking medians."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import median

from bench.scale.active.report import check_listeners, latency_bound
from bench.scale.active.run import ENGINES, WAVES, WITH_HYPER, plan, quantiles
from bench.scale.run import historical_limit
from .run import EMPTY_SECONDS, PAUSE_SECONDS, RECOVERY, SIZES, WARMERS

NS = 10**9


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def counters(clock, seconds, leaders):
    require(all(type(v) is int and v >= 0 for v in clock.values()), "invalid clock")
    require(clock["elapsed_ns"] >= seconds * NS, "short interval")
    matched = clock["threads_before"] - clock["lost"]
    require(leaders <= matched == clock["threads_after"] - clock["added"], "thread identities disagree")
    require(clock["cpu_ns"] >= 0 and clock["switches"] >= 0, "missing counters")


def triple(times):
    require(len(times) == 3 and times == sorted(times) and
            all(isfinite(t) and t >= 0 for t in times), "invalid latency")


def workload(data, size, waves):
    require(data["checked"] == size * waves, "missing replies")
    require(len(data["wave_ns"]) == len(data["peak_waiters"]) == waves, "missing waves")
    require(all(type(x) is int and x > 0 for x in data["wave_ns"]) and
            sum(data["wave_ns"]) <= data["wall_ns"], "invalid wave time")
    require(all(type(n) is int and 0 <= n <= size for n in data["peak_waiters"]), "invalid overlap")
    columns = [data[name + "_us"] for name in ("dispatch", "write", "exchange", "release")]
    for column in columns:
        triple(column)
    for dispatch, write, exchange, release, limit in zip(*columns, quantiles(data["wave_ns"])):
        require(write <= exchange and max(dispatch, exchange) <= release <= limit, "latency bound")
    require(columns[-1][-1] == round(max(data["wave_ns"]) / 1000, 2), "missing last client")
    require(any(data["peak_waiters"]) or columns[1] == columns[2], "missing post-write interval")
    latency_bound(data)


def waves(row):
    n = row["clients"]
    first, burst = row["first"], row["burst"]
    workload(first, n, 1)
    workload(burst, n, WAVES if n == 100 else 1)
    require(first["wall_ns"] + sum(burst["wave_ns"][1:]) <= burst["wall_ns"],
            "first wave exceeds trial")
    for key in ("peak_waiters", "wave_ns"):
        require(first[key][0] == burst[key][0], "first wave mismatch")

    for key in ("dispatch_us", "write_us", "exchange_us", "release_us"):
        require(first[key][-1] <= burst[key][-1], "first wave maximum exceeds whole trial")


def check(row):
    n = row["clients"]
    status = row["status"]
    if historical_limit(row):
        return
    leaders = 5 if row["server"].startswith("nginx x4") else 1
    if n == 100:
        counters(row["empty"], EMPTY_SECONDS, leaders)
    else:
        require(row["warmers"] == WARMERS, "setup concurrency")
    if status != "warmup failed":
        counters(row["quiet"], PAUSE_SECONDS, leaders)
    if status != "ok":
        require(status in ("warmup failed", "wave failed", "client failed") and
                not {"after", "first", "burst"}.intersection(row), "invalid failure")
        return
    require(min(row["cpu_ns"], row["setup_ns"]) > 0, "missing time")
    memory = [row[k] for k in ("before_kib", "warm_kib", "paused_kib", "end_kib")]
    memory.extend(row["samples_kib"])
    waves(row)
    first, burst = row["first"], row["burst"]
    if n == 100:
        require(len(row["after"]) == len(RECOVERY), "missing recovery")
        last = 0
        for target, (actual, kib) in zip(RECOVERY, row["after"]):
            require(actual >= target * NS and actual > last, "early or reordered recovery")
            last = actual
            memory.append(kib)
    else:
        require(first == dict(burst, wall_ns=first["wall_ns"]), "single wave mismatch")
        triple(row["gap_us"])
        require(row["quiet"]["elapsed_ns"] <= row["shortest_gap_ns"] and
                round(row["shortest_gap_ns"]/1000, 2) <= row["gap_us"][0],
                "missing pause")
    require(all(type(v) is int and v > 0 for v in memory), "invalid memory sample")


def read(lines, rounds=5, sizes=SIZES, engines=ENGINES):
    rows = {}
    for line in lines:
        row = json.loads(line)
        key = (row["round"], row["clients"], row["server"])
        require(key not in rows, "duplicate trial")
        check(row)
        rows[key] = row
    require(rows and set(rows) == set(plan(rounds, engines, sizes)), "incomplete matrix")
    check_listeners(rows.values(), engines)
    return rows


def rates(clock):
    return (clock["cpu_ns"] * 1000 / clock["elapsed_ns"],
            clock["switches"] * NS / clock["elapsed_ns"])


def metrics(row):
    whole = row["burst"]
    peak = max(row["warm_kib"], row["paused_kib"], row["end_kib"], *row["samples_kib"])
    return (*rates(row["quiet"]), row["first"]["release_us"][0]/1000,
            row["first"]["release_us"][1]/1000, row["first"]["dispatch_us"][1]/1000,
            row["first"]["exchange_us"][1]/1000, whole["checked"] * NS / whole["wall_ns"],
            row["cpu_ns"] / whole["checked"] / 1000, row["before_kib"]/1024,
            row["paused_kib"]/1024, peak/1024, row["end_kib"]/1024)


def report(rows, rounds, sizes, engines=ENGINES):
    failed = False
    for size in sizes:
        print(size, "server quiet-cpu-ms/s switches/s first-p50-ms first-p99-ms dispatch-p99-ms "
              "exchange-p99-ms rps cpu-us/GET before-MiB paused-MiB peak-MiB end-MiB")
        for name in engines:
            trials = [rows[r, size, name] for r in range(1, rounds+1)]
            misses = [(t["round"], t["status"]) for t in trials if t["status"] != "ok"]
            if misses:
                print(name, misses)
                failed |= any(kind != "worker limit" for _, kind in misses)
                trials = [row for row in trials if row["status"] == "ok"]
                if not trials:
                    continue
                print("  successful trials only", len(trials), "of", rounds)
            print(name, *(round(median(c), 2) for c in zip(*(metrics(t) for t in trials))))
            if size == 100:
                empty = [rates(t["empty"]) for t in trials]
                tail = [t["after"] for t in trials]
                print("  empty cpu-ms/s switches/s", *(round(median(c), 2) for c in zip(*empty)),
                      "after MiB", *(round(median(kib for _, kib in c)/1024, 2) for c in zip(*tail)),
                      "latest sample lag ms", round(max(actual/1e6 - target*1000
                          for seq in tail for target, (actual, _) in zip(RECOVERY, seq)), 2))
            else:
                print("  longest warm-to-write gap ms", round(max(t["gap_us"][-1] for t in trials)/1000, 2))
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="+")
    parser.add_argument("--size", type=int, action="append", choices=SIZES)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--with-hyper", action="store_true")
    args = parser.parse_args()
    engines = WITH_HYPER if args.with_hyper else ENGINES
    sizes = args.size or SIZES
    lines = (line for path in args.input for line in path.read_text().splitlines())
    raise SystemExit(report(read(lines, args.rounds, sizes, engines), args.rounds, sizes, engines))
