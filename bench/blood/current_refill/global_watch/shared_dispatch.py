"""Replay or capture the same four-CPU witness with private and shared work."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import four_dispatch, four_marks, shared_marks

ARMS = {"four": four_marks, "shared": shared_marks}


def run(path, binaries=None, reverse=False):
    with patch.object(four_dispatch, "ARMS", ARMS):
        return four_dispatch.run(path, binaries, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("FOUR", "SHARED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(run(args.path, args.capture, args.reverse))
