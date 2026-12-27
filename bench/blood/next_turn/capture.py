"""Run the same eight-owner burst with either, both or neither pause."""
import json
import os
from pathlib import Path
import sys

from ..public_refill.capture import PHASES, prev, require
from .build import HOLDS, PLAIN


def points(order):
    rows = [(name, phase, False) for phase in PHASES for name in (PLAIN, *HOLDS)]
    if order not in ("first", "reverse"):
        raise ValueError(order)
    return rows if order == "first" else rows[::-1]


def capture(folder, order):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    failed = False
    for point in points(order):
        row = prev.collect(folder, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                   or any(c-a >= prev.WINDOW for a, _, c in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
