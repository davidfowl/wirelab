"""Apply the existing client scheduler interruption to both new timers."""
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from ..reuse_clock import control
from ..reuse_clock.replay import observed, require
from .build import REARM, REUSE, SHORT


def points(extra=False):
    for wake in (True, False):
        for arm in ((REARM,) if extra else (SHORT, REUSE) if wake else (REUSE, SHORT)):
            yield arm, wake


def replay(path, pins, extra=False):
    failures = []
    with gzip.open(path, "rt") as source:
        for row, (arm, wake) in zip(map(json.loads, source), points(extra), strict=True):
            require(row["arm"] == arm and row["sha256"] == pins[arm], "pause identity")
            require(row["at_wake"] is wake, "pause placement")
            observed(row, [], paused=True)
            if not row["passed"]:
                failures.append((arm, wake, row["lost"], row["noticed"]))
    return failures


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 and assertions")
    failed = False
    for arm, wake in points(sys.argv[2:] == ["rearm"]):
        binary = Path(sys.argv[1]).resolve()/arm/"blood"
        os.sched_setaffinity(0, {0, 1})
        with control.suspended(wake) as pause:
            row = control.observed(binary, "crowded")
        row.update(pause=pause, at_wake=wake, arm=arm, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    sys.exit(int(failed))
