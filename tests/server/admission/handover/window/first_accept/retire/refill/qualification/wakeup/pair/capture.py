"""Keep the qualification bursts, two ordinary orders and a separate late-wake control."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..capture import collect, require, WINDOW
from ..qualify import capture


def points(reverse):
    rows = [(0, 8, n, "whole", name) for n in (0, 1, 2, 8) for name in ("wake", "pair")]
    rows.extend([(0, 512, n, "whole", name) for n in (1, 65) for name in ("wake", "pair")])
    rows.extend((0, 16, 3, case, "pair") for case in ("whole", "partial", "silent"))
    rows.append(("shift", "pair"))
    return rows[::-1] if reverse else rows


def traces(reverse):
    rows = [(name + delay + "_trace", phase, False)
            for phase in (0, 40) for delay in ("", "_delay") for name in ("prior", "pair")]
    return rows[::-1] if reverse else rows


def main(root, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    if mode == "controls":
        return capture.controls.run(root, "pair")
    if mode in ("first", "reverse"):
        with patch.object(capture, "schedule", points):
            return capture.run(root, mode == "reverse")
    require(mode in ("trace", "trace-reverse"), "unexpected mode")
    failed = False
    for point in traces(mode == "trace-reverse"):
        row = collect(root, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                   or any(c-a >= WINDOW for a, _, c in row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(), sys.argv[2]))
