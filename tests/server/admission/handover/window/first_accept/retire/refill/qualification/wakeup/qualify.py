"""Preserve the original rollover, shift, split and default-place checks."""
from pathlib import Path
import os
import sys
from unittest.mock import patch

from ... import capture
from ...capture import require


def cases(reverse, idle=False):
    quiet = [(0, 8, 0, "whole", name) for name in ("fresh", "wake")]
    if idle:
        yield from quiet
        return
    for *prefix, name in capture.schedule(reverse):
        yield (*prefix, "wake" if name == "joint" else "fresh")


def run(folder, reverse, idle=False):
    points = list(cases(reverse, idle))
    with patch.object(capture, "schedule", lambda _: points):
        return capture.run(folder, reverse)


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0,1 with assertions")
    root = Path(sys.argv[1]).resolve()
    mode = sys.argv[2]
    require(mode in ("controls", "first", "reverse", "idle"), "unknown schedule")
    sys.exit(capture.controls.run(root, "wake") if mode == "controls" else run(root, mode == "reverse", mode == "idle"))
