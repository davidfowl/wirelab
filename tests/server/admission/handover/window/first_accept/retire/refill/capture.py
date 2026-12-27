"""Keep post-handover-only and combined builds under the same client checks."""
import argparse
import json
import os
from pathlib import Path
import sys

from ....watch.batch import controls
from ..bursts import burst, require, WINDOW
from ..capture import sample


def schedule(reverse=False):
    points = [("shift", name) for name in ("plain", "joint")]
    for places, arrivals in ((8, 8), (512, 1), (512, 65)):
        for name in ("plain", "joint"):
            points.append((0, places, arrivals, "whole", name))
    points.extend((0, 16, 3, case, "joint") for case in ("whole", "partial", "silent"))
    return list(reversed(points)) if reverse else points


def run(work, reverse):
    failed = False
    for point in schedule(reverse):
        if point[0] == "shift":
            row = sample(work, *point)
            failed |= not row["passed"] or row["sent_ns"] > row["target_ns"]
        else:
            row = burst(work, point)
            failed |= ("error" in row or row["closed"] != list(range(row["waiting"]))
                       or row["reused"] != row["slots"]
                       or any(end-start >= WINDOW for start, _, end in row["stamps"]))
        print(json.dumps(row, separators=(",", ":")), flush=True)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--reverse", action="store_true")
    modes.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1")
    work = args.work.resolve()
    sys.exit(controls.run(work, "joint") if args.controls else run(work, args.reverse))
