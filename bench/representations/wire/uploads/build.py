"""Build the same request probe against pinned and single-conversion Http11 sources."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.segments.build import build as socket_build

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
BASE = "fc62fa15cc488ab87e4aaf76fb59d23b24ccb263"


def build(output, name, socket=False):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        paths = ("global.json", "Directory.Build.props", "examples/csharp", "src/csharp", "tests/library/csharp")
        sources = subprocess.check_output(["git", "--no-replace-objects", "archive", BASE, *paths], cwd=ROOT)
        subprocess.run(["tar", "-xf", "-"], input=sources, cwd=work, check=True)
        if name == "after":
            subprocess.run(["git", "apply", HERE / "trial.patch"], check=True, cwd=work,
                           env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(work.parent)))
        if "runtime-async=on" not in (work / "src/csharp/Http11/Http11.csproj").read_text():
            raise ValueError("expected runtime async")
        if socket:
            socket_build(work, output / name, False)
            if name == "after":
                subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                                "-o", output / "checks", "-p:AllowUnsafeBlocks=false",
                                "-p:UseSharedCompilation=false"], cwd=work, check=True)
            return
        project = work / "examples/csharp"
        (project / "Program.cs").unlink()
        shutil.copyfile(HERE / "Probe.cs", project / "Probe.cs")
        shutil.copyfile(work / "tests/library/csharp/TestConnection.cs", project / "TestConnection.cs")
        subprocess.run(["dotnet", "build", project, "-c", "Release", "-v:q", "-o", output / name,
                        "-p:UseSharedCompilation=false", "-p:AllowUnsafeBlocks=false",
                        f"-p:RestoreSources={work / 'empty'}"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--socket", action="store_true")
    parser.add_argument("--only", choices=("before", "after"))
    args = parser.parse_args()
    for name in ("before", "after"):
        if args.only in (None, name):
            build(args.output.resolve(), name, args.socket)
