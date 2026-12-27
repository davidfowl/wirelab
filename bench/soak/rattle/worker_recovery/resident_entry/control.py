"""Trace each diagnostic separately from the cold comparison."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..poll_storage.probe import quiet_stop
from ..report import require
from ..room.eight.refund.parked.capture import pins
from ..shared_idle import waits
from . import paused
from .capture import ARMS


def check(row, arm, digest):
    require((row["arm"], row["sha256"]) == (arm, digest), "control identity")
    require(type(row["stop_ns"]) is int and 0 < row["stop_ns"] < 1_000_000_000, "slow quiet stop")
    # Use the existing guarded trial unchanged. Both policies lacking
    # idle return use only unbounded waits in the two-worker control.
    mode = "shared" if arm == "shipping" else "both"
    for log, workers in zip(row["waits"], ([2] if arm == "shipping" else [1, 2]), strict=True):
        waits.check(dict(arm=mode, workers=workers, sha256=digest, logs=log), mode, workers, digest)


def capture(app, arm, trace):
    digest, = pins("Rattle", app)

    def emit(**result):
        row = dict(arm=arm, sha256=digest, **result)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        require(pins("Rattle", app) == [digest], "changed control binary")
        return row

    if trace:
        for case in paused.CASES:
            with TemporaryDirectory() as root:
                row = emit(**paused.observe(app, *case, Path(root)))
            paused.check(row, arm, digest, case)
    else:
        stop_ns = quiet_stop(app)
        logs = [waits.observe(app, n) for n in ([2] if arm == "shipping" else [1, 2])]
        check(emit(stop_ns=stop_ns, waits=logs), arm, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=(*ARMS, "previous"))
    parser.add_argument("app", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    if args.arm == "previous" and not args.trace:
        parser.error("the prior build is for the paused trace only")
    capture(args.app, args.arm, args.trace)
