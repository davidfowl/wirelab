"""Build the specialized endpoint consumer with rustc in two disposable trees."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CASES = ("before", "after")


def prepare(root, work, variant):
    src = work / "src/rattle"
    shutil.copytree(root / "src/rattle/src", src / "src")
    if variant == "after":
        subprocess.run(["git", "apply", HERE / "trial.patch"], cwd=work, check=True)
    return src


def compile_rust(src, *args):
    subprocess.run(["rustc", "--edition=2024", "-O", "-A", "dead_code", *args], cwd=src, check=True)


def build(root, output):
    for variant in CASES:
        dest = output / variant
        dest.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory() as tmp:
            src = prepare(root, Path(tmp), variant)
            lib = src / "libhttp11.rlib"
            compile_rust(src, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", lib)
            compile_rust(src, "--extern", f"http11={lib}", root / "bench/representations/specialize/routes.rs",
                         "-o", dest / "rattle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.root.resolve(), args.output.resolve())
