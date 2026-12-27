"""Measure the separate and packed cursors, keeping the same rounded transfer policy."""
from argparse import ArgumentParser
from contextlib import contextmanager
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..packed import run as packed
from ..packed.run import previous, require, timing
from ..packed.build import BASE

HERE = Path(__file__).parent
LAYOUTS = ("cursor", "packed")
PINS = dict.fromkeys(LAYOUTS, BASE)
# The inherited analysis pairs positions 0,2 and 1,3. Give raw trials
# their actual layout names instead of the old stock/comparison names.
ARMS = ("wide", "packed", "wideRepeat", "packedRepeat")
BUILDS = dict(zip(ARMS, LAYOUTS * 2, strict=True))
ORIGINAL = dict(zip(ARMS, timing.ARMS, strict=True))


@contextmanager
def layouts():
    with patch.object(previous, "PINS", PINS), patch.object(previous, "VARIANTS", LAYOUTS), \
            patch.object(timing, "BUILD", dict(zip(timing.ARMS, LAYOUTS * 2, strict=True))):
        yield


def capture(root, placement):
    with patch.object(timing, "ARMS", ARMS), patch.object(timing, "BUILD", BUILDS):
        os.sched_setaffinity(0, timing.PLACEMENT[placement][0])
        failed = [c for c in timing.cases() if timing.trial(root, placement, *c, PINS)]
    if failed:
        sys.exit(f"missed one-second probe deadline in {failed}")


def check(root, data):
    # Reuse the complete §638 checks, changing only the analysis labels.
    mapped = {}
    for name, rows in data.items():
        require(all(r["arm"] in ORIGINAL for r in rows), "layout arm")
        mapped[name] = [dict(r, arm=ORIGINAL[r["arm"]]) for r in rows]
    with layouts(), patch.object(timing, "archive", return_value=mapped):
        packed.measurements(root)
    return mapped


def report(root):
    samples = check(root, timing.archive(root))
    print("In the inherited report: copy/repeat = separate cursor, cursor/cursorRepeat = packed.")
    with layouts():
        previous.summarize(samples)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["guards", "shared", "apart", "report"])
    parser.add_argument("root", type=Path, nargs="?")
    args = parser.parse_args()
    if not __debug__ or (not args.root and args.action != "report"):
        parser.error("capture needs ROOT and all runs require assertions")
    root = (args.root or HERE).resolve()
    if args.action == "report":
        report(root)
    elif args.action == "guards":
        with layouts():
            previous.guards(root)
    else:
        capture(root, args.action)
