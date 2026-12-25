"""Validate the ordered trial matrix and compare five-trial windows."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

from measure import BATCH, LONG, SHORT, check, schedule
from report import comparisons

COUNTERS = ("gen0", "gen1", "gen2", "pause_ticks", "methods", "jit_ticks")


def read(path, trials):
    windows = defaultdict(lambda: defaultdict(list))
    with path.open() as stream:
        rows = csv.DictReader(stream)
        for group, tier, position, build in schedule(trials):
            for trial in range(1, trials + 1):
                for index in range(2):
                    row = next(rows, None)
                    if row is None or None in row or (
                            row["group"], row["tier"], row["position"], row["build"], row["batch"]
                    ) != (str(group), tier, str(position), build, str(BATCH)):
                        raise ValueError(f"Bad or missing trial at row {rows.line_num}")
                    check(row, trial, index)
                    end = 5 * ((trial + 4) // 5)
                    window = f"Trials {end-4}–{end}"
                    key = BATCH, tier, row["mode"], group, build
                    windows[window][key].append(row)
        if next(rows, None) is not None:
            raise ValueError("Unexpected extra data")
    return windows


def cpu_and_allocation(samples):
    return {key: (median(int(r["cpu_ticks"]) / (10 * int(r["requests"])) for r in rows),
                  median(int(r["managed_bytes"]) / int(r["requests"]) for r in rows))
            for key, rows in samples.items()}


def summarize(samples):
    totals = defaultdict(list)
    compiling = defaultdict(set)
    for key, rows in samples.items():
        if len(rows) != 5:
            raise ValueError("Expected five trials per handler")
        # Sum counters across the five intervals for this process and handler.
        totals[key[1:3]].append([sum(int(r[c]) for r in rows) for c in COUNTERS])
        if any(int(r["methods"]) or int(r["jit_ticks"]) for r in rows):
            compiling[key[1]].add(key[3:])
    comparisons(cpu_and_allocation(samples))
    for tier in sorted({k[1] for k in samples}):
        print(f"  {tier}, processes showing JIT activity during either handler: "
              f"{len(compiling[tier])}/{len(totals[tier, 'buffered'])}")
    for (tier, mode), processes in sorted(totals.items()):
        print(f"  {tier} {mode}, {len(processes)} processes, five intervals per process")
        for name, samples in zip(COUNTERS, zip(*processes)):
            print(f"    {name}: median {median(samples)}, range {min(samples)}..{max(samples)}, "
                  f"nonzero {sum(v > 0 for v in samples)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--extended", action="store_true", help="expect the extended default-tiering run")
    args = parser.parse_args()
    windows = read(args.samples, LONG if args.extended else SHORT)
    for name, window in windows.items():
        print(f"\n=== {name} ===")
        summarize(window)

    # Secondary comparison across all intervals of each process. The windows
    # share processes and cannot be counted as independent repetitions.
    pooled = defaultdict(list)
    for window in windows.values():
        for key, rows in window.items():
            pooled[key].extend(rows)
    print("\n=== All trials per process (exploratory) ===")
    comparisons(cpu_and_allocation(pooled))
