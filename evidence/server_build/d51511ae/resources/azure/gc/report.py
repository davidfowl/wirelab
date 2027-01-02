"""Summarize one recorded local hook session, without running a server."""
import csv
from pathlib import Path
import sys


def summarize(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    labels = [f"{name}{i}" for i in range(1, 21) for name in ("end", "quiet")]
    if [r["point"] for r in rows] != labels + ["collect", "after"]:
        raise ValueError("expected 20 sample pairs, one collection and a final observation")
    if any(r["cpus"] != "4" for r in rows):
        raise ValueError("wrong processor count")
    if int(rows[-2]["gen2"]) <= int(rows[-3]["gen2"]):
        raise ValueError("missing final full collection")

    end, quiet = rows[:40:2], rows[1:40:2]
    print("Balanced byte totals:", sum(r["rented"] == r["returned"] for r in rows), "of", len(rows))
    print("Empty shelves at rest:", sum(int(r["pool"]) == 0 for r in quiet), "of 20")
    print("Quiet intervals with a new GC index:",
          sum(a["gc_index"] != b["gc_index"] for a, b in zip(end, quiet, strict=True)))
    stock = [int(r["pool"]) / 2**20 for r in end]
    print(f"Stock at completion: {min(stock):.2f} to {max(stock):.2f} MiB")
    print("MiB           RSS    anon   total  commit     LOH  LOHgap    pool")
    for row in quiet + rows[-2:]:
        values = [int(row[k]) / 1024 for k in ("rss_kib", "anon_kib")]
        values += [int(row[k]) / 2**20 for k in ("total", "committed", "loh", "loh_frag", "pool")]
        print(f"{row['point']:9}", *(f"{v:7.2f}" for v in values))


if __name__ == "__main__":
    summarize(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("data.csv"))
