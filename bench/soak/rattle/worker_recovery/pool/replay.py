"""Check the pool records, separating early growth, absolute peak and client scheduling."""
import argparse
from pathlib import Path

from bench.soak import run
from ..burst.replay import replay
from ..report import read, require
from .measure import ORDER, PLAN, SMALL


def summarize(attempts, samples, plan=PLAN):
    rows = replay(attempts, samples, order=ORDER, work_plan=plan)
    offset = 0
    for row in rows:
        end = offset + plan[row["work"]][1]
        periods = samples[offset:end]
        offset = end
        for period in periods:
            require({"driver_ns", "queued_ns"} <= period.keys(), "missing scheduler counters")
        # These trials have two or three rounds. As in run.soak, the first
        # round sets the baseline. Test before rounding the displayed percent.
        first = periods[0]["quiet_kib"]
        later = max(p["quiet_kib"] for p in periods[1:])
        row.update(first_kib=first, later_kib=later, growth_miss=int(later > first * run.GROWTH),
                   ceiling_kib=periods[0]["ceiling_kib"], refused=sum(p["refused"] for p in periods),
                   slowest_ms=max(p["slowest_ms"] for p in periods))
        for name in ("active", "server_cpu", "client_cpu", "observer_cpu", "driver", "queued"):
            row[name + "_ms"] = round(sum(p[name + "_ns"] for p in periods) / 1e6, 3)
    return rows


def small(folder):
    attempts = list(read(folder / "small", "attempts.csv"))
    original = {}
    for row in read(folder, "attempts.csv"):
        require(original.setdefault(row["build"], row["sha256"]) == row["sha256"], "changed baseline")
    require(all(r["sha256"] == original.get(r["build"]) for r in attempts), "different control binary")
    return summarize(attempts, list(read(folder / "small", "samples.csv")), SMALL)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--small", action="store_true", help="check the small/ subdirectory against the main series")
    args = parser.parse_args()
    folder = args.folder
    records = small(folder) if args.small else summarize(
        list(read(folder, "attempts.csv")), list(read(folder, "samples.csv")))
    print(*records[0])
    for row in records:
        print(*row.values())
    print("Growth misses", sum(r["growth_miss"] for r in records),
          "peak misses", sum(r["over"] for r in records),
          "starts with any miss", sum(bool(r["over"] or r["misses"]) for r in records), "of", len(records))
