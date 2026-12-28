"""Run the original split and clock checks on stable and share."""
from argparse import ArgumentParser
from pathlib import Path

from . import dispatch, switch_build

PINS = {**switch_build.PLAIN, "share": "edff100df726689be98c96d649f0a71645b63f46230caa0540fe31c6bfaa6432"}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        dispatch.capture(args.capture.resolve(), args.file, False, PINS)
    raise SystemExit(dispatch.replay(args.file, False, PINS))
