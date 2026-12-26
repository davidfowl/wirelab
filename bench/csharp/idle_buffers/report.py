"""Check complete blocks before comparing process and managed measurements."""
import argparse
import csv
from pathlib import Path
from statistics import median

from .run import KINDS

# Expected server counter increments. Four original peers stay when the other 996 join.
STAGES = dict(start=0, four=256, open=1000, warm=12000, reuse=12000,
              medium=6000, large=2000, closed=1000)


def read(stream, rounds):
    if rounds <= 0:
        raise ValueError("need at least one round")
    data = {}
    rows = csv.DictReader(stream)
    for number in range(1, rounds + 1):
        remaining = set(KINDS)
        for order in range(1, len(KINDS) + 1):
            completed = 0
            previous = None
            for stage, count in STAGES.items():
                completed += count
                for forced in (0, 1):
                    row = next(rows, None)
                    if row is None:
                        raise ValueError("incomplete trial")
                    if not previous:
                        kind = row["kind"]
                        if kind not in remaining:
                            raise ValueError("duplicate or unknown build")
                        remaining.remove(kind)
                    if (row.pop("kind"), row.pop("stage")) != (kind, stage):
                        raise ValueError("unexpected trial order")
                    r = {key: int(value) for key, value in row.items()}
                    if (r["round"], r["order"], r["forced"], r["requests"], r["completed"]) != (
                            number, order, forced, count, completed):
                        raise ValueError("wrong block or response count")
                    if r["rss_kib"] != sum(r[k + "_kib"] for k in ("file", "anonymous", "other")):
                        raise ValueError("inconsistent RSS")
                    if r["last_heap"] < r["last_fragmented"] or min(r.values()) < 0:
                        raise ValueError("invalid counters")
                    if count and min(r["elapsed_ns"], r["cpu_ns"]) <= 0:
                        raise ValueError("missing time")
                    if forced and (r["gen2"] <= previous["gen2"] or
                                   any(r[k] != previous[k] for k in ("cpu_ns", "elapsed_ns"))):
                        raise ValueError("missing collection or inconsistent interval")
                    data[number, kind, stage, forced] = previous = r
    if next(rows, None) is not None:
        raise ValueError("extra data")
    return data


def report(data, rounds):
    print(f"{rounds * len(KINDS)} launches, {rounds * len(KINDS) * sum(STAGES.values())} responses")
    print("MiB medians. PSS and RSS before/after GC, occupied heap after GC.")
    for stage in STAGES:
        for kind in KINDS:
            pairs = [(data[i, kind, stage, 0], data[i, kind, stage, 1]) for i in range(1, rounds + 1)]
            columns = [median(row[j][key] for row in pairs) / 1024
                       for key in ("pss_kib", "rss_kib") for j in (0, 1)]
            columns.append(median(r["last_heap"] - r["last_fragmented"] for _, r in pairs) / 2**20)
            print(stage, kind, *(f"{x:.2f}" for x in columns))
    print("CPU us/request median, paired change vs stock median [min..max], higher count")
    for stage in ("reuse", "medium", "large"):
        for kind in KINDS:
            values, changes = [], []
            for i in range(1, rounds + 1):
                r = data[i, kind, stage, 0]
                values.append(r["cpu_ns"] / 1000 / r["requests"])
                changes.append(100 * (r["cpu_ns"] / data[i, "stock", stage, 0]["cpu_ns"] - 1))
            print(stage, kind, f"{median(values):.1f} {median(changes):+.1f}% "
                  f"[{min(changes):+.1f}..{max(changes):+.1f}] {sum(x > 0 for x in changes)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    with args.csv.open() as stream:
        report(read(stream, args.rounds), args.rounds)
