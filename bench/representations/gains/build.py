"""Build exactly the same specialized consumer against both library revisions."""
import argparse
from pathlib import Path
import shutil

from bench.representations.paths.build import build
from bench.representations.specialize.alloc import instrument
from bench.representations.specialize.build import prepare


def build_one(root, dest, mode):
    def setup(work, _):
        # Include the repository GC policy, which lives above the projects.
        shutil.copyfile(root / "Directory.Build.props", work / "Directory.Build.props")
        (instrument if mode == "meter" else prepare)(work, True)

    build(root, dest, True, mode == "native", prepare=setup)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base", type=Path)
    cli.add_argument("dest", type=Path)
    cli.add_argument("--mode", choices=["time", "meter", "native"], default="time")
    cli.add_argument("--only", choices=["before", "after"])
    args = cli.parse_args()
    for version, root in [("before", args.base.resolve()), ("after", Path.cwd())]:
        if not args.only or version == args.only:
            out = args.dest / "meter" if args.mode == "meter" else args.dest
            build_one(root, out / version, args.mode)
