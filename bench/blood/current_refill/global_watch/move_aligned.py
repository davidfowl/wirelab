"""Compare ordinary handover protection with and without aligned checks."""
from argparse import ArgumentParser
from pathlib import Path

from . import move_capture as capture, move_replay as check, vacancy_gate as gate

PINS = dict(release=gate.RELEASE_MOVE, aligned=gate.MOVE_ALIGNED)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("RELEASE", "ALIGNED"))
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--pause", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture.capture(args.path, args.capture, args.reverse, PINS, args.pause)
    raise SystemExit(check.replay(args.path, args.reverse, args.trace, PINS, args.pause))
