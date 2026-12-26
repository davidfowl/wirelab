"""Replay the fixed-body candidate and check all allocation intervals."""
from pathlib import Path
from statistics import median
import sys

from ..dispatch.report import REPEAT, read, verify
from .collection import KEYS
from .meter import CASES, ORDERS

HERE = Path(__file__).resolve().parent


def allocations(records, signatures):
    order = [(str(i), case, build) for i, pair in enumerate(ORDERS) for case in CASES for build in pair]
    data = {(case, build): [] for case in CASES for build in ORDERS[0]}
    for row, key in zip(records, order, strict=True):
        if (tuple(row[k] for k in ("round", "case", "build")) != key or row["n"] != "4096"
                or int(row["allocated_bytes"]) <= 0 or row["signature"] != signatures[key[1]]):
            raise ValueError(key)
        data[key[1:]].append(int(row["allocated_bytes"]) / 4096)
    return data


def collections(records, signatures):
    order = [(str(i), case, build) for i, pair in enumerate(ORDERS) for case in REPEAT for build in pair]
    data = {}
    for row, key in zip(records, order, strict=True):
        metrics = {k: int(row[k]) for k in (*KEYS, "warm_kib", "rss_kib", "dirty_kib", "post_kib", "post_dirty_kib")}
        if (tuple(row[k] for k in ("round", "case", "build")) != key or row["n"] != "6144"
                or row["signature"] != signatures[key[1]] or min(metrics.values()) < 0
                or not metrics["gen0"] >= metrics["gen1"] >= metrics["gen2"]
                or not metrics["committed"] >= metrics["heap"] > metrics["fragmented"]
                or not metrics["rss_kib"] >= metrics["dirty_kib"] > 0
                or not metrics["post_kib"] >= metrics["post_dirty_kib"] > 0
                or min(metrics["warm_kib"], metrics["allocated"]) == 0):
            raise ValueError(key)
        metrics["used"] = metrics["heap"] - metrics["fragmented"]
        data[key] = metrics
    return data


def report(root):
    if not __debug__:
        raise RuntimeError("enable assertions")
    rows = read(root / "repeat.csv")
    verify(rows, REPEAT, 96)
    signatures = {r["case"]: r["signature"] for r in read(HERE.parent / "dispatch/socket.csv")}
    for row in rows:
        if signatures[row["case"]] != row["signature"]:
            raise ValueError("response differs from dispatch experiment")
    data = allocations(read(root / "meter.csv"), signatures)
    print("managed bytes per exchange, medians and savings by cycle")
    for case in CASES:
        before, after = [data[case, build] for build in ORDERS[0]]
        print(case, round(median(before), 2), round(median(after), 2),
              *[round(a - b, 2) for a, b in zip(before, after, strict=True)])

    diagnostic = collections(read(root / "collection.csv"), signatures)
    print("collection diagnostics, medians of the two runs per build")
    for case in REPEAT:
        for metric in ("allocated", "gen0", "gen1", "gen2", "used", "committed", "rss_kib", "post_kib",
                       "dirty_kib", "post_dirty_kib"):
            a, b = [median(diagnostic[str(i), case, name][metric] for i in range(2)) for name in ORDERS[0]]
            print(case, metric, a, b, "change", b - a)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
