"""Validate archived runs and report absolute medians and matched comparisons."""
from pathlib import Path
import re
from statistics import median
import sys

from ..report import positive, read
from .run import ARMS, CASES, schedule, variant


def validate(rows):
    builds = {}
    for row, trial in zip(rows, schedule(), strict=True):
        _, case, mode, arm = trial
        if tuple(row[k] for k in ("batch", "case", "mode", "arm")) != trial:
            raise ValueError("order")
        if row["counts"] != CASES[case] or not all(map(positive, row["counts"].values())):
            raise ValueError("counts")
        for key, value in (("client", row["client"]), ((mode, variant(arm)), row["build"])):
            if not re.fullmatch("[0-9a-f]{64}", value) or builds.setdefault(key, value) != value:
                raise ValueError("binary change")
        if mode == "ordinary":
            rss, pss = row["held"]
            times = [row[k] for k in ("P50Ns", "P99Ns", "WallNs")]
            if not all(map(positive, [rss, pss, row["cpuNs"], *times])) or rss < pss or times != sorted(times):
                raise ValueError("ordinary sample")
        else:
            stages = [row[k] for k in ("warm", "held", "collected")]
            for stage in stages:
                gc = stage["collections"]
                if (not positive(stage["used"]) or not positive(stage["allocated"]) or len(gc) != 3 or
                        any(type(n) is not int or n < 0 for n in [*gc, stage["lastCommitted"]])):
                    raise ValueError("probe sample")
            for before, after in zip(stages, stages[1:]):
                if (after["allocated"] <= before["allocated"] or
                        any(a > b for a, b in zip(before["collections"], after["collections"]))):
                    raise ValueError("counter reversal")
            if stages[2]["collections"][2] - stages[1]["collections"][2] < 2:
                raise ValueError("missing collections")
    if len(set(builds.values())) != len(builds):
        raise ValueError("duplicate binary")


def values(row):
    if row["mode"] == "probe":
        return ((row["held"]["allocated"] - row["warm"]["allocated"]) / 3600,
                row["collected"]["used"] / 1024)
    return (row["cpuNs"] / 3.6e6, 3.6e12 / row["WallNs"], row["P50Ns"] / 1000,
            row["P99Ns"] / 1000, *row["held"])


def effects(stock, indexed, repeat, lazy):
    center = (indexed + repeat) / 2
    return (100 * (center - stock) / stock, 100 * (lazy - center) / center,
            100 * abs(indexed - repeat) / center)


def medians(samples):
    return " ".join(f"{median(column):.2f}" for column in zip(*samples, strict=True))


def probe_range(stock, candidate):
    changes = [b - a for a, b in zip(stock, candidate, strict=True)]
    return f"{median(changes):+.2f} [{min(changes):+.2f},{max(changes):+.2f}]"


def report(rows):
    validate(rows)
    print("case arm CPU_us req/s p50_us p99_us RSS_KiB PSS_KiB allocated_B/req held_GC_KiB")
    for case in CASES:
        group = [r for r in rows if r["case"] == case]
        for arm in ARMS:
            points = [r for r in group if variant(r["arm"]) == arm]
            print(case, arm, *(medians(values(r) for r in points if r["mode"] == mode)
                               for mode in ("ordinary", "probe")))
    print("case metric index_minus_stock[min,max] lazy_minus_index[min,max]")
    for case in CASES:
        probes = [r for r in rows if r["mode"] == "probe" and r["case"] == case]
        for field, metric in enumerate(("allocated_B/req", "held_GC_KiB")):
            stock, indexed, lazy = [[values(r)[field] for r in probes if r["arm"] == arm] for arm in ARMS]
            print(case, metric, probe_range(stock, indexed), probe_range(indexed, lazy))
    print("case batches metric percent_index_vs_stock percent_lazy_vs_index percent_control_gap")
    for case in CASES:
        runs = {(r["batch"], r["arm"]): values(r) for r in rows
                if r["mode"] == "ordinary" and r["case"] == case}
        for field, metric in enumerate(("cpu", "throughput", "p50", "p99", "rss", "pss")):
            pairs = [effects(*(runs[i, label][field] for label in ("stock", "indexed", "repeat", "lazy")))
                     for i in range(1, 9)]
            for label, section in (("all", pairs), ("first", pairs[:4]), ("reverse", pairs[4:])):
                print(case, label, metric, medians(section))


if __name__ == "__main__":
    report(read(Path(sys.argv[1])))
