"""Build the uninstrumented fixed and projected endpoint consumer in private copies."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.borrowing.build import CONSUMER, prepare as copy_baseline

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def prepare(work, trial, instrument=None):
    copy_baseline(ROOT, work, "before")
    if instrument:
        instrument(work)
    if trial == "after":
        subprocess.run(["git", "apply", HERE / "trial.patch"], check=True, cwd=work)


def build(output, trial):
    dest = output.resolve() / trial
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial)
        subprocess.run(["blood", "build", "--release", "--symbols", "-o", dest / "blood"],
                       cwd=work / CONSUMER, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("trials", choices=["before", "after"], nargs="+")
    args = parser.parse_args()
    for trial in args.trials:
        build(args.output, trial)
