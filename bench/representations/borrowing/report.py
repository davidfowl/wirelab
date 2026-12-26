"""Check the rotations and signatures before summarizing measured costs."""
import csv
from pathlib import Path
from statistics import median
import sys

from bench.representations.borrowing.component import COUNT
from bench.representations.borrowing.run import BUILDS, CASES, ORDERS


def read(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def compare(sample, mode, n):
    rows = read(sample / (mode + ".csv"))
    assert len(rows) == 8 * len(CASES[mode]) * 4
    for name in CASES[mode]:
        group = [r for r in rows if r["case"] == name]
        assert len(group) == 32 and len({r["signature"] for r in group}) == 1
        assert all(int(r["n"]) == n and int(r["warm_kib"]) > 0 for r in group)
        data = {(int(r["round"]), r["build"]): r for r in group}
        for i in range(8):
            for order, index in enumerate(ORDERS[i % 4]):
                assert int(data[i, BUILDS[index]]["order"]) == order

        def series(key, build):
            return [float(data[i, build][key]) for i in range(8)]

        for key in ["cpu_ns", "rss_kib", "private_dirty_kib", "p99_us"]:
            a, b = series(key, "before"), series(key, "copy")
            center = [(x + y) / 2 for x, y in zip(a, b)]
            assert all(v > 0 for v in a + b)
            gap = [100 * abs(x - y) / m for x, y, m in zip(a, b, center)]
            print(mode, name, key, f"base {median(center):.1f} gap {median(gap):.1f}%", end="")
            for trial in ["direct", "helper"]:
                values = series(key, trial)
                assert all(v > 0 for v in values)
                differences = [100 * (v/m - 1) for v, m in zip(values, center)]
                lower = sum(v < min(x, y) for v, x, y in zip(values, a, b))
                print(f" {trial} {median(values):.1f} {median(differences):+.1f}% {lower}/8", end="")
            print()


def heads(sample):
    rows = read(sample / "heads.csv")
    assert len(rows) == 8 * 4 * len(COUNT)
    for case, count in COUNT.items():
        subset = [r for r in rows if r["case"] == case]
        assert len(subset) == 32
        data = {}
        for r in subset:
            i, order = int(r["round"]), int(r["order"])
            assert int(r["n"]) == count and int(r["total_cpu_ns"]) > 0
            assert r["build"] == BUILDS[ORDERS[i % 4][order]]
            data[r["build"], i] = int(r["total_cpu_ns"]) / count
        series = {label: [data[label, i] for i in range(8)] for label in BUILDS}
        center = [(a + b) / 2 for a, b in zip(series["before"], series["copy"])]
        gap = [100 * abs(a - b)/m for a, b, m in zip(series["before"], series["copy"], center)]
        print(case, "ns/head", round(median(center)), f"gap {median(gap):.1f}%", end="")
        for label in ("direct", "helper"):
            changes = [100 * (x/m - 1) for x, m in zip(series[label], center)]
            print(f" {label} {median(series[label]):.0f} {median(changes):+.1f}%", end="")
        print()


def meter(sample):
    rows = read(sample / "meter.csv")
    assert len(rows) == 60
    by_case = {(r["build"], r["case"], int(r["close"])): r for r in rows}
    assert len(by_case) == len(rows)
    for case in ("small", "wide", "many", "one", "absent", "large", "fixed", "echo", "near", "long"):
        for close in (0, 1):
            before, direct, helper = [by_case[name, case, close] for name in ("before", "direct", "helper")]
            assert all(r["signature"] == before["signature"] and int(r["n"]) == (2 if close else 126)
                       for r in (before, direct, helper))
            assert all(helper[k] == direct[k] for k in direct if k != "build")
            assert int(direct["field_bytes"]) == 0 and int(direct["pushes"]) == 1
            assert int(direct["copied_bytes"]) == int(before["copied_bytes"]) - int(before["field_bytes"])
            if not close:
                print(case, "field bytes removed", before["field_bytes"], "capacity",
                      before["cap_bytes_added"], "to", direct["cap_bytes_added"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    sample = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    meter(sample)
    heads(sample)
    for mode, rounds in [("serial", 64), ("pipeline", 128), ("split", 64), ("repeat", 192), ("controls", 192)]:
        compare(sample, mode, rounds * 64)
