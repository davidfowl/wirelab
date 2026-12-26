"""Check each order against the scheduled controls before showing cost changes."""
import csv
from pathlib import Path
from statistics import median
import sys

from .inline import CASES, ORDERS


def read(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def report(rows):
    expected = [(i, j, case, build) for i, order in enumerate(ORDERS)
                for case in CASES[i:] + CASES[:i] for j, build in enumerate(order)]
    data = {}
    for row, key in zip(rows, expected, strict=True):
        i, j, case, build = key
        n = 4096 if case == "many128" else 16384
        if ((int(row["round"]), int(row["order"]), row["case"], row["build"]) != key or
                int(row["n"]) != n or min(int(row[k]) for k in ("cpu_ns", "wall_ns", "allocated_bytes")) <= 0):
            raise ValueError(key)
        data[case, i, build] = {k: int(row[k]) / n for k in ("cpu_ns", "wall_ns", "allocated_bytes")}
    for case in CASES:
        for metric in ("cpu_ns", "wall_ns", "allocated_bytes"):
            groups = [[data[case, i, name][metric] for i in range(len(ORDERS))]
                      for name in ("before", "copy", "after")]
            a, b, trial = groups
            base = [(x + y) / 2 for x, y in zip(a, b)]
            change = median(100 * (y/x - 1) for x, y in zip(base, trial))
            gap = median(100 * abs(x-y) / z for x, y, z in zip(a, b, base))
            wins = sum(z < min(x, y) for x, y, z in zip(a, b, trial))
            print(case, metric, round(median(base), 2), round(median(trial), 2),
                  f"{change:+.1f}% gap {gap:.1f}% lower {wins}/6")


if __name__ == "__main__":
    report(read(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("inline.csv")))
