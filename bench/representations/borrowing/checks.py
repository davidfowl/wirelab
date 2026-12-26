"""Replay the same buffered and split heads in disposable native Blood builds."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.borrowing.build import prepare


def check(root, trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(root, work, trial)
        package = work / "src/blood"
        shutil.copyfile(Path(__file__).with_suffix(".blood"), package / "checks.blood")
        print(trial, flush=True)
        cmd = ["blood", "test", "--release", "--engine", "native", "checks.blood"]
        result = subprocess.run(cmd, cwd=package, check=True, stdout=subprocess.PIPE, text=True,
                                env={**os.environ, "BLOOD_NO_VERDICT_CACHE": "1"})
        print(result.stdout, end="")
        if "executed=1" not in result.stdout.split() or "passed=1" not in result.stdout.split():
            raise RuntimeError(f"{trial} did not run and pass the native split check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("trials", nargs="+", choices=["before", "direct", "helper"])
    args = parser.parse_args()
    for trial in args.trials:
        check(args.root.resolve(), trial)
