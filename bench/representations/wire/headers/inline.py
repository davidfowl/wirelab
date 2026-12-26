"""Compare checked synchronous request fields. Start the process clock after warmup."""
import csv
from pathlib import Path
import sys

from ..uploads.inline import sample
from bench.representations.lifetime.report import effect
from .socket_run import ORDER

CASES = ("fixed", "lower", "mixed", "ignored", "wide", "split", "chunked")
COUNT = 16384


def schedule():
    for i in range(len(ORDER)):
        for case in CASES[i:] + CASES[:i]:
            start = (i + CASES.index(case)) % len(ORDER)
            for j, build in enumerate(ORDER[start:] + ORDER[:start]):
                yield i, j, case, build


def collect(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("round,order,case,build,n,cpu_ns,wall_ns,allocated_bytes".split(","))
    for i, j, case, build in schedule():
        path = root / ("before" if build == "copy" else build) / "Example.dll"
        writer.writerow([i, j, case, build, COUNT, *sample(path, case, COUNT)])
        sys.stdout.flush()


def report(path):
    data = {case: [{} for _ in ORDER] for case in CASES}
    with path.open() as f:
        for row, key in zip(csv.DictReader(f), schedule(), strict=True):
            i, j, case, build = key
            numbers = {k: int(row[k]) / COUNT for k in ("cpu_ns", "wall_ns", "allocated_bytes")}
            if ((int(row["round"]), int(row["order"]), row["case"], row["build"]) != key or
                    int(row["n"]) != COUNT or min(numbers.values()) <= 0):
                raise ValueError(key)
            data[case][i][build] = numbers
    for case, rotations in data.items():
        for build in ORDER:
            if build in ("before", "copy"):
                continue
            pairs = [dict(raw, after=raw[build]) for raw in rotations]
            for metric in ("cpu_ns", "wall_ns", "allocated_bytes"):
                base, candidate, change, gap, wins = effect(pairs, metric)
                print(case, build, metric, round(base, 2), round(candidate, 2),
                      f"{change:+.1f}% gap {gap:.1f}% lower {wins}/{len(ORDER)}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    (report if args.report else collect)(args.path)
