"""Check the complete paired run and summarize each server and workload."""
import argparse
import csv
from statistics import median

from bench.paired.run import BUILDS, LANES, PER_CONNECTION, SERVERS, SIZES


def report(rows):
    groups = {}
    counts = set()
    for row in rows:
        engine = row["server"]
        values = {k: int(v) for k, v in row.items() if k != "server"}
        key = values["lanes"], values["body_bytes"], values["trial"]
        pair = groups.setdefault(key, {})
        if (engine in pair or min(values.values()) <= 0 or
                not values["p50_ns"] <= values["p99_ns"] <= values["wall_ns"]):
            raise ValueError(f"Invalid counters or duplicate server for {key}")
        pair[engine] = values
        counts.add((values["warmup"], values["requests"]))
    if len(counts) != 1 or any(n % (PER_CONNECTION*max(LANES)) for n in next(iter(counts))):
        raise ValueError("Inconsistent sample sizes")
    trials = max(trial for _, _, trial in groups)
    labels = {name for pair in groups.values() for name in pair}
    servers = BUILDS if labels == set(BUILDS) else SERVERS
    candidate, baseline = servers[::-1] if servers == BUILDS else servers
    if (trials % 2 or len(groups) != trials * len(LANES) * len(SIZES) or
            any(lanes not in LANES or size not in SIZES or
                tuple(pair) != (servers if trial % 2 else servers[::-1])
                for (lanes, size, trial), pair in groups.items())):
        raise ValueError("Expected complete alternating pairs for each workload")
    warmup, n = counts.pop()
    print(f"{trials} pairs per workload, {warmup:,} warmups and {n:,} measured GETs per server process.\n")
    print("| Lanes | Body B | Server | CPU µs/GET [min–max] | Allocated B/GET | Peak MiB | GET/s | p50 µs | p99 µs |")
    print("| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    comparisons = []
    for lanes in LANES:
        for size in SIZES:
            pairs = [groups[lanes, size, trial] for trial in range(1, trials+1)]
            for engine in servers:
                data = [pair[engine] for pair in pairs]
                cpu = [row["cpu_ns"]/n/1000 for row in data]
                alloc = median(row["allocated_bytes"]/n for row in data)
                peak = median(row["peak_kib"]/1024 for row in data)
                rate = median(n*1e9/row["wall_ns"] for row in data)
                p50 = median(row["p50_ns"]/1000 for row in data)
                p99 = median(row["p99_ns"]/1000 for row in data)
                print(f"| {lanes} | {size:,} | {engine} | {median(cpu):.2f} [{min(cpu):.2f}–{max(cpu):.2f}] "
                      f"| {alloc:,.1f} | {peak:.2f} | {rate:,.0f} | {p50:.1f} | {p99:.1f} |")
            delta = [(pair[candidate]["cpu_ns"] - pair[baseline]["cpu_ns"])/n/1000 for pair in pairs]
            fewer = sum(pair[candidate]["allocated_bytes"] < pair[baseline]["allocated_bytes"] for pair in pairs)
            comparisons.append(f"| {lanes} | {size:,} | {median(delta):+.2f} | "
                               f"{sum(d < 0 for d in delta)}/{trials} | {fewer}/{trials} |")
    print(f"\n| Lanes | Body B | Median paired {candidate} minus {baseline} CPU µs/GET "
          f"| {candidate} lower CPU | {candidate} allocated less |")
    print("| ---: | ---: | ---: | ---: | ---: |")
    print(*comparisons, sep="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=argparse.FileType("r"))
    report(csv.DictReader(parser.parse_args().csv))
