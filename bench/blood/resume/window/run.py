"""Force exact saves separately from traffic on the two uninstrumented binaries."""
from argparse import ArgumentParser
from contextlib import contextmanager
import os
from pathlib import Path
from unittest.mock import patch

from tests.library import slow_heads
from tests.server.partial_heads import run as load
from tests.server.partial_heads.cursor import timing
from ..full.run import trace
from ..lazy.build import BASE

ARMS = ("probe", "window")
PINS = dict.fromkeys(ARMS, BASE)


@contextmanager
def schedule():
    # Preserve the 66 waves. Stop at 4 KiB, then offer 17 bytes before
    # completing each POST and the GET behind it. Measure both barriers.
    first = load.PIECES[:-2]
    pieces = (*first, b"y" * (4096 - sum(map(len, first))), b"z" * 17)
    with patch.object(load, "PIECES", pieces), patch.object(timing, "PIECES", pieces), \
         patch.object(load, "SAMPLES", (1, 65, 66)), \
         patch.dict(timing.BUILD, copy="probe", repeat="probe", cursor="window", cursorRepeat="window"):
        yield


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("action", choices=("first", "reverse", "eof", "guards", *timing.PLACEMENT))
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    root, mode = args.root.resolve(), args.action
    if mode == "guards":
        binary = root / "plain/window"
        print("window", timing.digest(binary), flush=True)
        with timing.server([str(binary), str(timing.PORT)], timing.PORT):
            for case in (slow_heads.half, slow_heads.splits, slow_heads.trickle, slow_heads.deadline):
                print(case.__name__, case(timing.PORT), flush=True)
    elif mode in timing.PLACEMENT:
        os.sched_setaffinity(0, timing.PLACEMENT[mode][0])
        with schedule():
            failed = [case for case in timing.cases() if timing.trial(root, mode, *case, PINS)]
            if failed:
                raise SystemExit(f"missed one-second probe in {failed}")
    else:
        for arm in ARMS[::-1] if mode == "reverse" else ARMS:
            trace(root, arm, mode == "reverse", mode == "eof")
