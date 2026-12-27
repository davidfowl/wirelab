"""Keep the §649 schedules, observations and pass condition intact."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..drain_clock import capture as old, qualify

ARM = "dispatch"
CONTROL = old.CONTROL


def cases(order):
    old.require(order in ("first", "reverse"), "order")
    with patch.object(old, "PAIR", ARM):
        return old.cases(order)


def capture(folder, order):
    old.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    if order in ("matrix", "back", "controls", "paused", "gap"):
        with patch.object(qualify, "PAIR", ARM):
            return qualify.capture(folder, order)
    failed = False
    for arm, delay, close in cases(order):
        binary = folder / arm / "blood"
        digest = sha256(binary.read_bytes()).hexdigest()
        row = dict(arm=arm, delay=delay, close=close, sha256=digest,
                   **old.trial(binary, delay, close))
        old.require(sha256(binary.read_bytes()).hexdigest() == digest, "changed build")
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not old.compressed.check(row, (arm, delay), digest)
    return int(failed)


if __name__ == "__main__":
    if len(sys.argv) == 4:
        old.require(sys.argv[3] in ("group", "ack"), "unknown listener")
        ARM = sys.argv[3]
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
