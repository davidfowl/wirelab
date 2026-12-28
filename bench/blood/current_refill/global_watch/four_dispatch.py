"""Run the existing four-CPU witness with the one and four guest builds."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import direct_marks, dispatch_width, four_marks

ARMS = {"one": direct_marks, "four": four_marks}


def run(path, binaries=None, reverse=False):
    with patch.object(dispatch_width, "ARMS", ARMS):
        if binaries:
            dispatch_width.capture(path, dict(zip(ARMS, binaries, strict=True)), reverse)
        return dispatch_width.replay(path.read_text().splitlines(), reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("ONE", "FOUR"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(run(args.path, args.capture, args.reverse))
