"""Use the existing public admission and split deadline checks unchanged."""
from argparse import ArgumentParser
from pathlib import Path

from . import public
from .. import dispatch

PIN = "5785927a702ce29dd2d186d66cbe0a30d79daf7e372123be9667aed30777360f"
RECHECK = "764d545f9ee6bf5731cbb5e61901850356c55062fc05b6c655339af7d97d31a0"


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--split", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--recheck", action="store_true")
    args = parser.parse_args()
    pin = RECHECK if args.recheck else PIN
    if args.binary:
        with public.hosts(args.binary.resolve(), pin) as apps:
            if not args.split:
                raise SystemExit(public.gates(apps))
            public.capture(apps, args.split, args.reverse, pin)
    if not args.split:
        parser.error("provide a binary or a split capture")
    raise SystemExit(dispatch.replay(args.split, args.reverse, public.pins(pin)))
