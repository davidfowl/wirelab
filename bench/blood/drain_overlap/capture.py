"""Use the §665 schedule and move the forced pause to the first owner."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..drain_events.capture import observed, require, serial, writers
from ..drain_budget.capture import order
from .build import LEAD


def schedule(reverse):
    plan = [(("fence" if arm == "ack" else LEAD)+suffix, phase)
            for suffix in ("", "_pause", "_trace", "_start") for arm, phase in order(False)]
    return plan[::-1] if reverse else plan


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "assertions, CPUs 0,1")
    if mode not in ("events", "backwards", "ordinary"):
        with patch.object(serial, "ARM", LEAD):
            return serial.capture(folder, mode)
    failed = False
    plan = schedule(mode == "backwards")
    for arm, phase in (plan[:4] if mode == "ordinary" else plan):
        trial = observed if arm.endswith(("_trace", "_start")) else writers.trial
        row = trial(folder, arm, phase)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not writers.check(row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
