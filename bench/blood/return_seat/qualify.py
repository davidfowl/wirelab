"""Run the unchanged admission checks for each native trial, including large bursts."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

from tests.server.admission.handover.window.first_accept.retire import capture as shifted
from ..eligibility.capture import prev, require


def points(arm, reverse):
    rows = [(0, 8, n, "whole", arm) for n in (0, 1, 2, 8)]
    rows.extend((0, 512, n, "whole", arm) for n in (1, 65))
    rows.extend((0, 16, 3, kind, arm) for kind in ("whole", "partial", "silent"))
    rows.append(("shift", arm))
    return rows[::-1] if reverse else rows


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0 and 1")
    _, root, arm, mode = sys.argv
    require(arm in ("stock", "safe", "refill", "pair"), "unknown build")
    folder = Path(root).resolve()
    if mode == "controls":
        sys.exit(prev.capture.controls.run(folder, arm))
    require(mode in ("first", "reverse", "shift"), "unknown schedule")
    def select(reverse):
        return [("shift", arm)] if mode == "shift" else points(arm, reverse)

    # The older shift driver reserves "stock" for its selector binary.
    # Here stock always means the unmodified shipping build.
    with patch.dict(shifted.ARMS, clear=True), patch.object(prev.capture, "schedule", select):
        sys.exit(prev.capture.run(folder, mode == "reverse"))
