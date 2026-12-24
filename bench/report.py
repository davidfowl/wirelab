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
        workload.add((n, int(row["warmup"])))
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
    n, warm = workload.pop()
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=argparse.FileType("r"), default=sys.stdin, nargs="?")
    summarize(csv.DictReader(parser.parse_args().csv))
