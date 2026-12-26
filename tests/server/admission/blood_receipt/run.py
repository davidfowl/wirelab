"""Record Linux response stamps alongside the eight-worker Blood workload."""
import argparse
from pathlib import Path
import time

from ..blood_busy import run as busy
from ..receive_stamps.run import observed


def schedule():
    for case in busy.schedule():
        yield dict(case, read_hold_ms=0)
    for split in (False, True):
        yield dict(repeat=0, apart=True, split=split, logged=True,
                   hold_ms=0, read_hold_ms=busy.HOLD_MS)


def stamped(port, slots, *, trace, split, before_send):
    def hold(peer, number):
        # The initial replies precede the worker pool and the waiter. Defer
        # reading follow-up 1 so that the waiter can overlap verification.
        if number == 1:
            before = time.monotonic_ns()
            time.sleep(trace["read_hold_ms"] / 1000)
            trace["read_holds"][peer.getsockname()[1]] = [before, time.monotonic_ns()]

    trace["read_holds"] = {}
    observed(port, slots, trace=trace, split=split, before_send=before_send,
             before_read=hold if trace["read_hold_ms"] else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpus", required=True, type=int, nargs=2)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    busy.capture(args.output, args.cpus, args.revision, cases=schedule, driver=stamped)
