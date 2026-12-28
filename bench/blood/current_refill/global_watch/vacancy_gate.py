"""Use the existing public admission and split deadline checks unchanged."""
from argparse import ArgumentParser
from pathlib import Path

from . import public
from .. import dispatch

PIN = "5785927a702ce29dd2d186d66cbe0a30d79daf7e372123be9667aed30777360f"


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--split", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.binary:
        with public.hosts(args.binary.resolve(), PIN) as apps:
            if not args.split:
                raise SystemExit(public.gates(apps))
            public.capture(apps, args.split, args.reverse, PIN)
    if not args.split:
        parser.error("provide a binary or a split capture")
    raise SystemExit(dispatch.replay(args.split, args.reverse, public.pins(PIN)))
