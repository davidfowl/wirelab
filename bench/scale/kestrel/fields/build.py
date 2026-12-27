"""Compile the comparison with one untouched shipping library."""
from pathlib import Path
import shutil
import subprocess
import sys

from ..dated.build import ROOT, compile_project

PIN = "17c0eade3ac3940868012db5a27cb1744090d2ff"
HERE = Path(__file__).resolve().parent


def build(work):
    tree = work / "tree"
    tree.mkdir(parents=True)
    data = subprocess.check_output(["git", "archive", PIN, "src/csharp", "global.json",
                                    "Directory.Build.props", "bench/paired/Paired.csproj"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=data, check=True)
    host = tree / "bench/paired"
    shutil.copy(HERE / "Program.cs.in", host / "Program.cs")
    compile_project(host, work / "stock")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
