"""Interleave the two timers at every queue depth, then invert the order."""
import json
import os
from pathlib import Path
import sys

from ..announced_turn.capture import passed, require, wave
from .build import CONTROL, REARM, REUSE, SHORT, TRACE


def cases(order):
    if order == "repeat":
        return [(SHORT, 70, 8)] * 4
    if order == "trace":
        return [(TRACE, phase, k) for phase in (20, 70) for k in range(1, 8)]
    require(order in ("first", "reverse", "guard", "guard-reverse", "rearm", "rearm-reverse"), "unknown order")
    arms = {"guard": (REUSE,), "rearm": (REARM,)}.get(order.split("-")[0], (CONTROL, SHORT))
    points = [(arm, phase, k) for phase in (20, 70) for k in range(9) for arm in arms]
    return points[::-1] if order.endswith("reverse") else points


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 and assertions")
    failed = False
    for point in cases(sys.argv[2]):
        row = wave(Path(sys.argv[1]).resolve(), point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not passed(row)
    sys.exit(int(failed))
