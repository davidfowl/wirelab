"""Use the existing fresh-reply workload before giving any owner extra time to age."""
import json
import os
from pathlib import Path
import sys

from ..eligibility.capture import failures, require, wave
from .trial import ARMS


def points():
    for order in (0, 1):
        for phase in (20, 70):
            for arm in ARMS[::-1] if order else ARMS:
                yield order, phase, 8, False, arm


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0 and 1 with assertions")
    failed = False
    for point in points():
        row = wave(Path(sys.argv[1]).resolve(), point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= bool(failures(row))
    sys.exit(int(failed))
