"""Medians of each case and server. Usage: python -m bench.deployment.smallest.report FILE.csv"""
from collections import defaultdict
import csv
from statistics import median
import sys


def main(path):
    rows = defaultdict(list)
    with open(path) as file:
        for row in csv.DictReader(file):
            rows[row["case"], row["server"]].append(row)
    print("| Case | Server | Rounds | Ready MiB | Connections open MiB | Range | Not file-backed | 1 s after close | Peak RSS | CPU µs/GET | p99 µs |")
    print("|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|")
    for (case, name), found in sorted(rows.items(), key=lambda item: (item[0][0], median(float(r["after_kib"]) for r in item[1]))):
        def mid(field, scale=1024):
            return f"{median(float(r[field]) for r in found) / scale:.1f}"
        span = sorted(float(r["after_kib"]) / 1024 for r in found)
        print("|", " | ".join([case, name, str(len(found)), mid("ready_kib"), mid("after_kib"), f"{span[0]:.1f}–{span[-1]:.1f}",
                               mid("after_anon_kib"), mid("closed_kib"), mid("peak_rss_kib"), mid("cpu_us", 1), mid("p99_us", 1)]), "|")


if __name__ == "__main__":
    main(sys.argv[1])
