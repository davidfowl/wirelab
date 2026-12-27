"""Build the same endpoint consumer against two revisions of the HTTP reader."""
import argparse
from pathlib import Path

from bench.representations.paths.build import build
from bench.representations.specialize.alloc import instrument
from bench.representations.specialize.build import prepare


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--candidate", type=Path, default=Path.cwd(),
                        help="checkout with the length patch applied")
    parser.add_argument("--only", choices=["before", "after"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--native", action="store_true", help="native Rattle timing build, no proof verdict")
    mode.add_argument("--alloc", action="store_true", help="separate GC and compatibility allocation pass")
    args = parser.parse_args()
    if args.baseline.samefile(args.candidate):
        parser.error("use separate checkouts for baseline and candidate")
    for version, root in [("before", args.baseline.resolve()), ("after", args.candidate.resolve())]:
        if args.only and args.only != version:
            continue
        dest = args.dest / "meter" if args.alloc else args.dest
        build(root, dest / version, True, args.native, prepare=instrument if args.alloc else prepare)
