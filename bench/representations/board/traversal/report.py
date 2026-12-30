"""Replay all timings and separate probes. Compare the array arm with both controls."""
from pathlib import Path
import re
import sys

from ..first.report import medians, positive, probe_range, read, values
from ..first.run import CASES, variant
from .run import ARMS, MIXES, schedule


def validate(rows):
    builds = {}
    keys = set("batch case layout mode arm counts client build held".split())
    for row, expected in zip(rows, schedule(), strict=True):
        _, case, _, mode, arm = expected
        metrics = "warm collected" if mode == "probe" else "cpuNs WallNs P50Ns P99Ns"
        if set(row) != keys.union(metrics.split()):
            raise ValueError("fields")
        if tuple(row[k] for k in ("batch", "case", "layout", "mode", "arm")) != expected:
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
                if set(stage) != {"used", "allocated", "collections", "lastCommitted"}:
                    raise ValueError("probe fields")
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


def effects(stock, indexed, repeat, array):
    center = (indexed + repeat) / 2
    return (100 * (array - stock) / stock, 100 * (array - center) / center,
            100 * abs(indexed - repeat) / center)


def report(rows):
    validate(rows)
    groups = {mix: [r for r in rows if (r["case"], r["layout"]) == mix] for mix in MIXES}
    print("case layout arm CPU_us req/s p50_us p99_us RSS_KiB PSS_KiB allocated_B/req held_GC_KiB")
    for mix, group in groups.items():
        for arm in ARMS:
            points = [r for r in group if variant(r["arm"]) == arm]
            print(*mix, arm, *(medians(values(r) for r in points if r["mode"] == mode)
                                for mode in ("ordinary", "probe")))
    print("case layout metric array_minus_stock[min,max] array_minus_index[min,max]")
    for mix, group in groups.items():
        probes = [r for r in group if r["mode"] == "probe"]
        for field, metric in enumerate(("allocated_B/req", "held_GC_KiB")):
            stock, indexed, array = [[values(r)[field] for r in probes if r["arm"] == arm] for arm in ARMS]
            print(*mix, metric, probe_range(stock, array), probe_range(indexed, array))
    print("case layout batches metric percent_array_vs_stock percent_array_vs_index percent_control_gap")
    for mix, group in groups.items():
        runs = {(r["batch"], r["arm"]): values(r) for r in group if r["mode"] == "ordinary"}
        for field, metric in enumerate(("cpu", "throughput", "p50", "p99", "rss", "pss")):
            pairs = [effects(*(runs[i, label][field] for label in ("stock", "indexed", "repeat", "array")))
                     for i in range(1, 9)]
            for label, section in (("all", pairs), ("first", pairs[:4]), ("reverse", pairs[4:])):
                print(*mix, label, metric, medians(section))


if __name__ == "__main__":
    report(read(Path(sys.argv[1])))
