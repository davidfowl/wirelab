"""Rotate fresh .NET worker settings on exactly the same apphosts."""
import argparse
import os
from pathlib import Path
from unittest.mock import patch

from ..capture import capture, sample
from ...cold.run import REPEAT, TRIALS


def order(reverse=False, smoke=False, omit=False):
    positions = (0, 1, 3, 4) if smoke else range(len(REPEAT))
    for pos in reversed(positions) if reverse else positions:
        arm, reader = REPEAT[pos]
        if omit and arm != "stock":
            continue
        mode = ("omit" if omit else "four") if arm == "stock" else "default"
        runtimes = ("jit", "aot")
        if bool(pos % 2) != reverse:
            runtimes = runtimes[::-1]
        for runtime in runtimes:
            for count in ((128, 1) if reverse else (1, 128)):
                for trial in range(1 if smoke else TRIALS):
                    yield mode, pos, reader, runtime, count, trial


def verify_pool(row, mode):
    if any(type(row[key]) is not int or row[key] < 0 for key in
           ("workers", "io", "before", "oldIO", "returnedWorkers", "drained")):
        raise ValueError("invalid pool snapshot")
    if row["mode"] != mode or not row["io"]:
        raise ValueError("wrong configuration")
    if (row["before"], row["oldIO"]) != ((0, 0) if mode == "default" else (2, row["io"])):
        raise ValueError("unexpected previous minima")
    if row["workers"] != (2 if mode == "default" else 4):
        raise ValueError("wrong worker minimum")


def measure(folder, point):
    mode, *launch = point
    with patch.dict(os.environ, WIRELAB_WORKERS=mode):
        row = sample(folder, launch)
    row["point"] = point
    try:
        verify_pool(row, mode)
    except ValueError as exc:
        if mode != "omit" or str(exc) != "wrong worker minimum" or row["workers"] != 2:
            raise
    else:
        if mode == "omit":
            raise ValueError("omitted setter went undetected")
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--omit", action="store_true")
    args = parser.parse_args()
    capture(args.folder.resolve(), args.smoke or args.omit,
            schedule=lambda smoke: order(args.reverse, smoke, args.omit), measure=measure)
