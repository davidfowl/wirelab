"""Keep the shared-queue witness and distinguish exhausted room credits."""
from argparse import ArgumentParser
from pathlib import Path
import sys
from unittest.mock import patch

from . import four_dispatch, shared_marks
from ..gates import require

PIN = "10a0ac78e3f71e7f244ead929d54da6fd3e9d8e0326e73f430fd90653c7c0c72"


def replay(row):
    projected, accepted, refused = [], [0]*4, [0]*4
    for line in row["marks"]:
        kind, *fields = line.split()
        if kind in ("quota", "send"):
            room, serial, limit, offset, stamp, ok, seat = map(int, fields)
            require(0 <= room < 4, "room")
            if kind == "quota":
                require(ok == 0, "credit exhaustion")
                refused[room] += 1
                line = "send " + " ".join(fields)
            else:
                require(ok == 1, "channel refused a reserved guest")
                accepted[room] += 1
        projected.append(line)
    print("accepted by room", accepted, "at limit", refused)
    with patch.object(shared_marks, "PIN", PIN):
        return shared_marks.replay(dict(row, marks=projected))


def run(path, binaries=None, reverse=False):
    arms = {"shared": shared_marks, "credit": sys.modules[__name__]}
    with patch.object(four_dispatch, "ARMS", arms):
        return four_dispatch.run(path, binaries, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("SHARED", "CREDIT"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(run(args.path, args.capture, args.reverse))
