"""Summarize whole independent launches, preserving the two workloads per process."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median
import sys

from .run import ACTUAL, BUILDS, FIELD_CASES, MODES, REQUESTS, SPLIT_CASES, schedule


def samples(rows, control=False, cases=SPLIT_CASES):
    expected = [(pair, mode, build, case)
                for pair, mode, build in schedule(control) for case in cases]
    observed = [(int(r["pair"]), r["tiering"], r["build"], r["case"]) for r in rows]
    if observed != expected:
        raise ValueError("missing, reordered or duplicate sample")
    data = {}
    for key, row in zip(observed, rows):
        elapsed = [float(row[f"ns{i+1}"]) for i in range(ACTUAL)]
        ticks, hz, observed_ns = (int(row[k]) for k in ("cpu_ticks", "hz", "observer_ns"))
        if (not all(map(math.isfinite, elapsed)) or min(*elapsed, ticks, hz, observed_ns) <= 0
                or int(row["bytes"]) < 0):
            raise ValueError(f"invalid counters for {key}")
        data[key] = (ticks * 1e6 / hz / (REQUESTS * ACTUAL),
                     sum(elapsed) / 1000 / (REQUESTS * ACTUAL))
    return data


def change(before, after):
    return 100 * (after / before - 1)


def compare(data, mode, case):
    def values(pair, build):
        if case != "difference":
            return data[pair, mode, build, case]
        split = data[pair, mode, build, "split"]
        links = data[pair, mode, build, "links"]
        return tuple(s - l for s, l in zip(split, links))

    indices = sorted({i for i, m, _, _ in data if m == mode})
    pairs = [tuple(values(i, build) for build in BUILDS) for i in indices]
    losses = sum(a[0] < b[0] and a[1] < b[1] for a, b in pairs)
    changes = []
    for index, metric in enumerate(("CPU", "wall")):
        deltas = [change(a[index], b[index]) for a, b in pairs if a[index] > 0]
        pct = median(deltas) if len(deltas) == len(pairs) else None
        changes.append(pct)
        formatted = "n/a" if pct is None else f"{pct:+.1f}%"
        print(f"| {mode} | {case} | {metric} |", end=" ")
        for values_by_build in zip(*pairs):
            xs = [v[index] for v in values_by_build]
            print(f"{median(xs):.3f} ({min(xs):.3f}–{max(xs):.3f}) |", end=" ")
        print(f"{formatted} | {sum(a[index] < b[index] for a, b in pairs)}/{len(pairs)} |")
    return losses, losses >= 7 and all(p is not None and p > 5 for p in changes)


def main(path, control, fields=False):
    if path is None:
        path = Path(__file__).with_name("control.csv" if control else "runs.csv")
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    cases = FIELD_CASES if fields else SPLIT_CASES
    data = samples(rows, control, cases)
    print("Bytes/op:", sorted({int(r["bytes"]) for r in rows}))
    print("Throttled periods:", sum(int(r["throttles"]) for r in rows))
    ratios = [int(r["observer_ns"]) / sum(float(r[f"ns{i+1}"]) for i in range(ACTUAL))
              for r in rows]
    print(f"Observer/BDN range: {min(ratios):.3f}–{max(ratios):.3f}")
    alert = False
    for mode in MODES:
        for case in cases if fields else (*cases, "difference"):
            losses, repeated = compare(data, mode, case)
            if fields or case == "split":
                print(f"{mode} {case} slower on both metrics: {losses}/{2 if control else 8}", file=sys.stderr)
                alert |= repeated
    if alert:
        raise SystemExit("Investigate repeated slowdown before adopting the change")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("--control", action="store_true", help="separate two-pair comparison")
    parser.add_argument("--fields", action="store_true", help="check chunked and Host-only timings")
    args = parser.parse_args()
    if args.fields and not args.path:
        parser.error("--fields requires the field measurement CSV")
    main(args.path, args.control, args.fields)
