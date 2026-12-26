"""Validate paired writer samples. Report ns/op, CPU deltas and bytes per op."""
import csv
from pathlib import Path
import statistics
import sys


def report(file):
    cases = ("Number", "Start", "Get", "GetRent", "Echo3", "Echo4096", "Fit", "Grow")
    variants = ("current", "literal")
    rows = {}
    with file.open() as source:
        for row in csv.DictReader(source):
            trial, variant, test = int(row["round"]), row["variant"], row["case"]
            key = (trial, variant, test)
            if key in rows or row["order"] != ("reverse" if trial % 4 >= 2 else "forward"):
                raise ValueError(key)
            rows[key] = tuple(int(row[f]) for f in ("iterations", "size", "wall_ticks", "cpu_ticks", "allocated"))
    trials = range(1, 9)
    if set(rows) != {(i, v, c) for i in trials for v in variants for c in cases}:
        raise ValueError("Incomplete pairs")
    print("case current_wall literal_wall paired_wall_change wins current_cpu literal_cpu paired_cpu_change wins max_alloc")
    for test, size in zip(cases, (3, 54, 129, 129, 78, 4174, 8192, 8193)):
        samples = [r for key, r in rows.items() if key[2] == test]
        if len({r[0] for r in samples}) != 1 or any(r[1] != size or min(r[:4]) <= 0 for r in samples):
            raise ValueError(test)
        current, literal = [[rows[i, v, test] for i in trials] for v in variants]

        def median_ns(samples, field):
            return statistics.median(s[field] * 100 / s[0] for s in samples)

        def paired(field):
            change = [b[field] / a[field] - 1 for a, b in zip(current, literal)]
            return f"{statistics.median(change):+.1%} {sum(x < 0 for x in change)}/8"

        allocation = max(s[4] / s[0] for s in current + literal)
        print(f"{test} {median_ns(current, 2):.2f} {median_ns(literal, 2):.2f} "
              f"{paired(2)} "
              f"{median_ns(current, 3):.2f} {median_ns(literal, 3):.2f} {paired(3)} {allocation:g}")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
