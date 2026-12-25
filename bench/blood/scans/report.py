"""Report paired medians. Never discard a slow run or an incomplete pair."""
import csv
from pathlib import Path
from statistics import median
import sys

from bench.blood.scans.run import workloads


def report(path):
    with path.open() as data:
        rows = list(csv.DictReader(data))
    if not rows:
        raise ValueError("empty measurement")
    native = "cpu_ns" not in rows[0]
    cases = [case for case, (_, cut) in workloads().items() if not native or cut is None]
    columns = ["wall_ns"] if native else ["cpu_ns", "wall_ns", "p99_ns", "rss_kib"]
    if native and "process_ns" in rows[0]:
        columns.append("process_ns")
    values = {}
    for row in rows:
        pair, position = int(row["pair"]), int(row["position"])
        key = row["case"], pair, row["build"]
        if pair < 0 or row["case"] not in cases:
            raise ValueError(f"unknown pair or workload {key}")
        if int(row["requests"]) <= 0 or any(int(row[name]) <= 0 for name in columns):
            raise ValueError(f"nonpositive sample {key}")
        if key in values or row["build"] not in ("baseline", "candidate"):
            raise ValueError(f"duplicate or unknown run {key}")
        if position != ((pair % 2) ^ int(row["build"] == "candidate")):
            raise ValueError(f"bad ordering {key}")
        values[key] = row
    pairs = max(int(row["pair"]) for row in rows) + 1
    if pairs % 2 or len(values) != len(cases) * 2 * pairs:
        raise ValueError(f"unbalanced {path}")
    print(path, pairs, "pairs")
    for case in cases:
        for metric in columns:
            base, changed = [], []
            for pair in range(pairs):
                a, b = (values[case, pair, name] for name in ("baseline", "candidate"))
                if a["requests"] != b["requests"]:
                    raise ValueError("different sample counts")
                count = int(a["requests"]) if metric in ("cpu_ns", "wall_ns", "process_ns") else 1
                base.append(int(a[metric]) / count)
                changed.append(int(b[metric]) / count)
            delta = [100 * (y / x - 1) for x, y in zip(base, changed)]
            print(f"{case:6s} {metric:8s} {median(base):10.1f} {median(changed):10.1f}"
                  f" {median(delta):+6.1f}% {sum(d < 0 for d in delta):2d}/{pairs} lower")


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        report(Path(filename))
