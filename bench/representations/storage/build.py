"""Apply independent trials to disposable copies of the same libraries."""
import argparse
from functools import partial
from pathlib import Path
import subprocess

from bench.representations.paths.build import build
from bench.representations.specialize.alloc import instrument
from bench.representations.specialize.build import prepare


def setup(work, trial, *, consumer):
    if trial:
        for language in ("csharp", "blood", "rattle"):
            patch = Path(__file__).resolve().parent / language / "trial.patch"
            subprocess.run(["git", "apply", patch], check=True, cwd=work)
    consumer(work, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only", choices=["before", "after"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--alloc", action="store_true")
    mode.add_argument("--native", action="store_true")
    args = parser.parse_args()
    consumer = partial(setup, consumer=instrument if args.alloc else prepare)
    for version in ("before", "after"):
        if args.only and args.only != version:
            continue
        dest = args.dest / "meter" if args.alloc else args.dest
        build(args.baseline.resolve(), dest / version, version == "after", args.native, prepare=consumer)
