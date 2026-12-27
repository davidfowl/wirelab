"""Hold the same uninstrumented builds to the original stricter burst expectations."""
from pathlib import Path
import json
import os
import sys

from ...watch.batch.qualification.parked.cadence.dispatch.run import burst, require, WINDOW


def schedule():
    for attached, waiting in ((8,8), (512,1), (512,65)):
        for name in ("ordinary", "plain"):
            yield 0, attached, waiting, "whole", name


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0,1}, "pin to CPUs 0,1")
    work = Path(sys.argv[1]).resolve()
    failed = False
    for point in schedule():
        row = burst(work, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= ("error" in row or row["closed"] != list(range(row["waiting"]))
                   or row["reused"] != row["slots"] or any(end-start >= WINDOW for start,_,end in row["stamps"]))
    sys.exit(int(failed))
