"""Run the existing positive and negative framing tests in disposable native builds."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.borrowing.build import CONSUMER, prepare


def verify(root, trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(root, work, trial)
        for path in ("examples/blood", "tests/library/blood"):
            shutil.copytree(root / path, work / path,
                            ignore=shutil.ignore_patterns(".blood", "bin", "hello", "checks"))
        (work / "workspace.blood").write_text(
            f'Workspace {{ members: ["src/blood", "{CONSUMER}", "examples/blood", "tests/library/blood"] }}\n')
        for cmd in (["check"], ["lint"], ["test", "representation_tests.blood"]):
            subprocess.run(["blood", *cmd], cwd=work / "src/blood", check=True)
        env = dict(os.environ, BLOOD_EXAMPLE=str(work / "hello"), BLOOD_CHECKS=str(work / "checks"))
        for src, name in [("examples/blood", "hello"), ("tests/library/blood", "checks")]:
            subprocess.run(["blood", "build", "--release", "-o", work / name], cwd=work / src, check=True)
        for name in ("consumers", "framing_edges", "early_refusal", "legacy", "cve_public", "targets"):
            subprocess.run([sys.executable, "-B", "-m", "tests.library." + name, "blood"],
                           env=env, cwd=root, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", nargs="+", choices=["before", "direct", "helper"])
    args = parser.parse_args()
    for trial in args.trials:
        print(trial, flush=True)
        verify(Path.cwd(), trial)
