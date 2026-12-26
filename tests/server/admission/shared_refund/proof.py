"""Compile the lifetime and aggregate budget lemmas in a fresh Lean path."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
LEAN = HERE.parents[3] / "lean"


def build(folder, name):
    return subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                          cwd=folder, env=dict(os.environ, LEAN_PATH=str(folder)),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for source in (LEAN / "StreamLength.lean", LEAN / "BodyBudget.lean", HERE / "Residual.lean"):
            shutil.copy(source, work)
            result = build(work, source.stem)
            if result.returncode or "sorry" in result.stdout:
                raise ValueError(result.stdout)
            print(result.stdout.strip())
        source = work / "Residual.lean"
        baseline = source.read_text()
        for ignored in ("active", "running"):
            # Change just the independent admission obligation.
            target = "if active || running then charge else 0"
            if baseline.count(target) != 1:
                raise ValueError("cannot locate admission rule")
            source.write_text(baseline.replace(target, target.replace(ignored, "false")))
            result = build(work, "Residual")
            if not result.returncode or "omega could not prove" not in result.stdout:
                raise ValueError(result.stdout)
            print("Lean rejected omission of", ignored)
