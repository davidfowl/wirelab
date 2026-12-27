"""Run the paired 35 ms pauses against the guarded refill."""
import json
import os
from pathlib import Path
import sys

from ..eligibility.capture import prev, require

ARM = "pair_delay_trace"
PHASES = (0, 40)


def capture(folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    failed = False
    for phase in PHASES:
        row = prev.collect(folder, (ARM, phase, False))
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                   or any(c-a >= prev.WINDOW for a, _, c in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve()))
