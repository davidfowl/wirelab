"""Use the existing public example controls against the isolated overlap arm."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from ..announced_turn.capture import passed, require, wave
from ..confirmed_queue import controls
from ..reuse_clock import control
from .capture import PAIR


def points(reverse):
    cases = [(PAIR, phase, k) for phase in (20, 70) for k in range(9)]
    return cases[::-1] if reverse else cases


def emit(row):
    print(json.dumps(row, separators=(",", ":")), flush=True)


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    binary = folder/PAIR/"blood"
    digest = sha256(binary.read_bytes()).hexdigest()
    failed = False
    if mode == "controls":
        controls.capture(binary)
    elif mode == "paused":
        for wake in (True, False):
            os.sched_setaffinity(0, {0, 1})
            with control.suspended(wake) as pause:
                row = control.observed(binary, "crowded")
            emit(dict(row, pause=pause, at_wake=wake, arm=PAIR, sha256=digest))
            failed |= not row["passed"]
    elif mode in ("gap", "gap_trace"):
        from . import gap
        if mode == "gap_trace":
            binary = folder/(PAIR + "_trace")/"blood"
            digest = sha256(binary.read_bytes()).hexdigest()
        for protected in ((True,) if mode == "gap_trace" else (False, True)):
            row = gap.trial(binary, protected=protected)
            emit(dict(row, sha256=digest, protected=protected))
            gap.check(row, protected=protected)
    else:
        require(mode in ("matrix", "back"), "unknown order")
        for point in points(mode == "back"):
            row = wave(folder, point)
            emit(row)
            failed |= not passed(row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
