"""Check one waiter with eight incumbents. Keep the original split deadline."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import turnover

MARKED = "6a7b038fc196ab1f7cf7f36c342274d3e5e10055e55b39e5178b8a90326fef34"
PINS = dict(turnover.PINS, marked=MARKED)


def capture(file, binaries, reverse):
    with patch.multiple(turnover, MARKED=MARKED, PINS=PINS):
        turnover.capture(file, binaries, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("plain", type=Path)
    parser.add_argument("marked", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    capture(args.file, (args.plain, args.marked), args.reverse)
