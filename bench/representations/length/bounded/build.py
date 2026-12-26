"""Build the same native endpoint consumer with three Blood length readers."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.borrowing.build import CONSUMER

ROOT = Path(__file__).resolve().parents[4]
BUILDS = ("before", "decimal", "trial", "copy")
BEFORE = "60c39a57bef4f209e041294ae8ee4853af6d4d13"
DECIMAL = "9c1fef876c4f782e0143a5291b7a920b0bce9534"


def prepare(work, trial):
    for path in (Path("src/blood"), CONSUMER):
        shutil.copytree(ROOT / path, work / path,
                        ignore=shutil.ignore_patterns(".blood", "wire", "bin", "obj"))
    (work / "workspace.blood").write_text(
        f'Workspace {{ members: ["src/blood", "{CONSUMER}"] }}\n')
    if trial != "trial":
        rev = {"decimal": DECIMAL, "before": BEFORE}[trial]
        for name in ("server.blood", "request.blood"):
            path = Path("src/blood", name)
            raw = subprocess.check_output(["git", "show", f"{rev}:{path}"], cwd=ROOT)
            (work / path).write_bytes(raw)


def consumer(output, trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial)
        subprocess.run(["blood", "build", "--release", "--symbols", "-o", output / trial / "blood"],
                       cwd=work / CONSUMER, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("target", choices=["consumer", "heads"])
    args = parser.parse_args()
    output = args.output.resolve()
    for trial in BUILDS[:-1]:
        (output / trial).mkdir(parents=True, exist_ok=True)
        if args.target == "consumer":
            consumer(output, trial)
        else:
            from .heads import compile_heads
            compile_heads(output, trial)
