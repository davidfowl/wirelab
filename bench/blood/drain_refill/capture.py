"""Run §665 with exactly the prior watcher and its inline alternative."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..drain_events import capture as prior
from ..drain_events.capture import observed, require, serial, writers

INLINE = "fence_inline"


def schedule(reverse):
    cases = []
    for arm, delay in prior.schedule(reverse):
        base, sep, suffix = arm.partition("_")
        cases.append((("fence" if base == "fifo" else INLINE) + sep + suffix, delay))
    return cases


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "assertions, CPUs 0,1")
    if mode not in ("events", "backwards"):
        with patch.object(serial, "ARM", INLINE):
            return serial.capture(folder, mode)
    failed = False
    for arm, delay in schedule(mode == "backwards"):
        trial = observed if arm.endswith(("_trace", "_delay")) else writers.trial
        row = trial(folder, arm, delay)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not writers.check(row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
