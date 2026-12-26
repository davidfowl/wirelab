"""Trace a disposable native Rattle hello. Build :hello once before running this."""

import argparse
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import tempfile

from evidence.rattle_probe import PROJECT, ROOT, build, prepare


def instrument(work, base):
    prepare(work, base)
    (work / "examples").mkdir()
    shutil.copyfile(PROJECT / "examples/hello.rs", work / "examples/hello.rs")
    patch = Path(__file__).with_suffix(".patch")
    subprocess.run(["patch", "-p1", "--batch", "--forward", "--fuzz=0", "-i", patch],
                   cwd=work, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new executable path")
    parser.add_argument("--base", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="Bazel execution root of the ordinary native build")
    args = parser.parse_args()
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        instrument(work, args.base.resolve())
        verdict = build(work, graph, entry="hello")
        with args.output.open("xb") as out:
            out.write(verdict.read_bytes())
        args.output.chmod(0o700)


if __name__ == "__main__":
    main()
