"""Apply field recognition prototypes in temporary copies of one baseline."""
import argparse
from functools import partial
from pathlib import Path
import subprocess

from bench.representations.paths.build import build
from bench.representations.specialize.alloc import instrument
from bench.representations.specialize.build import prepare


def configure(work, trial, *, consumer):
    if trial:
        for language in ("csharp", "blood", "rattle"):
            patch = Path(__file__).resolve().parent / language / "trial.patch"
            subprocess.run(["git", "apply", patch], cwd=work, check=True)
    consumer(work, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--native", action="store_true", help="separate timing build without proof verdict")
    args = parser.parse_args()
    for version in ("before", "after"):
        if args.only and args.only != version:
            continue
        for folder, consumer in [(args.dest, prepare), (args.dest / "meter", instrument)]:
            build(args.baseline.resolve(), folder / version, version == "after", args.native,
                  prepare=partial(configure, consumer=consumer))
            if args.native:
                break
