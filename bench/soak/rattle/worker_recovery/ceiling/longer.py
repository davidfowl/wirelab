"""Repeat the long recovery run with two builds in turn, then the new build for 60 periods.

python -m bench.soak.rattle.worker_recovery.ceiling.longer OLD_SOAK NEW_SOAK OUTPUT
Each soak binary needs its .verdict beside it. OUTPUT must not exist."""
import csv
from pathlib import Path
import sys

from ..long_run import measure as long

FIELDS = ("run", "start", "build", "work", "period", "quiet_kib", "peak_kib", "ceiling_kib", "served", "errors")


def main(old, new, output):
    output.mkdir()
    pairs = [(work, build) for i, work in enumerate(long.PLAN)
             for build in (("old", "new") if i % 2 == 0 else ("new", "old"))]
    long.measure({"old": old, "new": new}, pairs + pairs[::-1], output / "pairs")
    long.PERIODS = 60
    long.PLAN = {work: (factory, 60, 900) for work, (factory, _, _) in long.SHORT.items()}
    long.measure({"new": new}, [("fixed_rotate", "new"), ("chunks_keep", "new")], output / "long")
    with (output / "periods.csv").open("w", newline="") as file:
        rows = csv.DictWriter(file, FIELDS, extrasaction="ignore", lineterminator="\n")
        rows.writeheader()
        for run in ("pairs", "long"):
            with (output / run / "samples.csv").open() as source:
                rows.writerows({"run": run, **row} for row in csv.DictReader(source))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
