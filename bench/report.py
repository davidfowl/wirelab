"""Summarize completed trials of bench.library. Reject missing trials and inconsistent counters."""
import argparse
import csv
from collections import defaultdict
from statistics import median
import sys


def summarize(rows):
    trials = defaultdict(dict)
    workload = set()
    for row in rows:
        name, trial = row["server"], int(row["trial"])
        n, wall, cpu = (int(row[k]) for k in ("requests", "wall_ns", "cpu_ns"))
        workload.add((n, int(row["warmup"]), int(row.get("lanes", 1))))
        if min(n, wall, cpu, trial) <= 0 or trial in trials[name]:
            raise ValueError("Nonpositive counter or duplicate trial")
        data = {k: float(v) for k, v in row.items() if k != "server"}
        rss = [data[k] for k in ("idle_kib", "warm_kib", "end_kib", "hwm_kib")]
        if (min(rss) <= 0 or data["peak_kib"] != max(rss)
                or data["cpu_us_per_request"] != round(cpu/n/1000, 3)
                or data["cpu_pct_one_core"] != round(100*cpu/wall, 2)
                or data["rps"] != round(n*1e9/wall)
                or not 0 < data["p50_us"] <= data["p99_us"]):
            raise ValueError(f"Inconsistent counters for {name} trial {trial}")
        trials[name][trial] = data
    if len(workload) != 1:
        raise ValueError("Expected one nonempty workload")
    count = max(max(t) for t in trials.values())
    if any(set(t) != set(range(1, count + 1)) for t in trials.values()):
        raise ValueError("Incomplete trial set")
    n, warm, lanes = workload.pop()
    if lanes < 1 or n % lanes or warm % lanes:
        raise ValueError("Uneven lane counts")
    if lanes > 1:
        print(f"{lanes} concurrent clients share the total request count.\n")
    print(f"{count} trials per server, {warm:,} warmup and {n:,} measured requests per trial. "
          "Each column gives the median across trials. Brackets show the full CPU range.\n")
    print("| Server | CPU µs/req [min–max] | CPU % of one core | Idle MiB | Warm MiB | Peak MiB | Req/s | p50 µs | p99 µs |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, records in trials.items():
        def mid(key):
            return median(row[key] for row in records.values())
        cpu = [row["cpu_us_per_request"] for row in records.values()]
        print(f"| {name} | {median(cpu):.1f} [{min(cpu):.1f}–{max(cpu):.1f}] | {mid('cpu_pct_one_core'):.1f} "
              f"| {mid('idle_kib')/1024:.2f} | {mid('warm_kib')/1024:.2f} | {mid('peak_kib')/1024:.2f} "
              f"| {mid('rps'):,.0f} | {mid('p50_us'):,.1f} | {mid('p99_us'):,.1f} |")


def writers(rows):
    groups = defaultdict(list)
    pairs = defaultdict(set)
    for row in rows:
        size, name, build = int(row["body_bytes"]), row["server"], row["build"]
        pairs[size, name].add(build)
        groups[size].append({**{k: v for k, v in row.items() if k != "build"}, "server": f"{name} {build}"})
    if (set(pairs) != {(n, s) for n in (3, 65536) for s in ("Blood", "C#", "Rattle")}
            or any(builds != {"before", "after"} for builds in pairs.values())):
        raise ValueError("Missing response writer workload or build")
    for size, group in sorted(groups.items()):
        print(f"### {size:,} bytes\n")
        summarize(group)
        print()


def allocations(rows):
    groups = defaultdict(dict)
    sizes = {}
    for row in rows:
        k = row["workload"]
        group = groups[k, row["server"]]
        trial = int(row["trial"])
        v = {name: int(value) for name, value in row.items() if name not in ("server", "workload")}
        size = v["requests"], v["read_bytes"], v["write_bytes"]
        if (trial in group or min(*size, trial, v["cpu_ticks"], v["wall_ticks"]) <= 0 or
                sizes.setdefault(k, size) != size or
                sum(v[key + "_alloc"] for key in ("receive", "handler", "send", "other")) != v["total_alloc"]):
            raise ValueError(f"Inconsistent allocation measurement for {k}")
        group[trial] = v
    count = max(max(g) for g in groups.values())
    if any(set(groups[k, build]) != set(range(1, count + 1))
           for k in ("links", "wide", "many", "split") for build in ("before", "after")):
        raise ValueError("Incomplete allocation pairs")
    print("| Input | Build | Receive B | Handler B | Send B | Other B | Total B | CPU µs |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for (name, label), runs in groups.items():
        def per(key):
            return median(r[key] / r["requests"] for r in runs.values())
        totals = " | ".join(f"{per(k + '_alloc'):,.0f}" for k in ("receive", "handler", "send", "other", "total"))
        print(f"| {name} | {label} | {totals} | {per('cpu_ticks')/10:.2f} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=argparse.FileType("r"), default=sys.stdin, nargs="?")
    rows = csv.DictReader(parser.parse_args().csv)
    if "total_alloc" in (rows.fieldnames or ()):
        allocations(rows)
    elif "build" in (rows.fieldnames or ()):
        writers(rows)
    else:
        summarize(rows)
