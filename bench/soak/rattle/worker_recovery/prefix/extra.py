"""Original mixed, partial and one-byte cases in both orders on three adapters."""
import argparse
from pathlib import Path

from .capture import ARMS, HERE
from .replay import pins
from ..allocation.measure import EXTRA, measure
from ..burst.replay import replay
from ..report import read, require
from ..size_class import paused

BUILDS = ("ordinary", *ARMS)
ORDER = BUILDS + BUILDS[::-1]


def verify():
    folder = HERE / "extra"
    attempts = list(read(folder, "attempts.csv"))
    rows = list(read(folder, "samples.csv"))
    require({r["build"]: r["sha256"] for r in attempts} ==
            {"ordinary": paused.archive_pins()["ordinary"], **pins()}, "extra hashes")
    trials = replay(attempts, rows, order=ORDER, work_plan=EXTRA)
    items = iter(rows)
    for trial in trials:
        period = [next(items) for _ in range(EXTRA[trial["work"]][1])]
        for row in period:
            if row["work"] == "partial":
                require(row["prefix_bytes"] == 8 and row["free_during"] == 0, "prefix")
                pause = (row["paused_kib"], row["after_kib"])
                require(min(pause) > 0 and max(pause) == row["wave_peak_kib"], "paused memory")
            else:
                require(all(row[k] == 0 for k in ("prefix_bytes", "free_during", "paused_kib", "after_kib"))
                        and row["wave_peak_kib"] == row["rss_kib"], "unexpected pause")
            require(row["driver_ns"] > 0 and row["queued_ns"] >= 0, "driver counters")
        for k in ("errors", "driver_ns", "queued_ns", "cut", "refused", "reset"):
            trial[k] = sum(r[k] for r in period)
        trial["limit"] = period[0]["ceiling_kib"]
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, nargs=4, metavar=("FOLDER", "ORDINARY", "ZERO", "TWO"))
    args = parser.parse_args()
    if args.capture:
        out, *paths = args.capture
        raise SystemExit(measure(dict(zip(BUILDS, paths, strict=True)), ORDER, out, True))
    results = verify()
    print(*results[0])
    for trial in results:
        print(*trial.values())
