"""Replay paired launches for two ways to leave the socket thread."""
import argparse
import csv
from math import isfinite
from pathlib import Path
from statistics import median

from ....idle_buffers.capacity.run import MEASURE, PEERS
from ..report import report
from .run import LABELS, order


def read(rows, reverse=False):
    data = {label: [] for label in LABELS.values()}
    for row, key in zip(rows, order(reverse), strict=True):
        if (int(row["round"]), int(row["position"]), row["mode"]) != key:
            raise ValueError("wrong launch")
        if (int(row["requests"]), int(row["new_connections"]), int(row["final_sweep"])) != (MEASURE, 0, PEERS):
            raise ValueError("requests, reconnects or sweep")
        if not 0 <= int(row["gen2"]) <= int(row["gen0"]):
            raise ValueError("collection counts")
        trial = dict(cpu=int(row["cpu_ns"]) / MEASURE / 1000, rps=1e9 * MEASURE / int(row["wall_ns"]),
                     p50=float(row["p50_us"]), p99=float(row["p99_us"]),
                     alloc=int(row["allocated"]) / MEASURE,
                     pss=int(row["pss_kib"]) / 1024, rss=int(row["rss_kib"]) / 1024)
        if not all(0 < v and isfinite(v) for v in trial.values()) or trial["p50"] > trial["p99"]:
            raise ValueError("invalid measurement")
        data[key[2]].append(trial)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    path = args.path or Path(__file__).with_name("reverse.csv" if args.reverse else "plain.csv")
    with path.open() as samples:
        data = read(csv.DictReader(samples), args.reverse)
    report(data)
    for key in ("cpu", "p99", "alloc", "pss"):
        pairs = zip(data["early"], data["reuse"], strict=True)
        changes = [100 * (reuse[key] / early[key] - 1) for early, reuse in pairs]
        print(f"{key} reuse vs early median {median(changes):+.1f}%, lower in {sum(c < 0 for c in changes)}/{len(changes)}")
