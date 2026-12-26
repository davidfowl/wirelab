"""Build the same borrowed endpoint consumer in disposable C# source trees."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def prepare(root, work, version):
    for file in ("global.json", "Directory.Build.props"):
        shutil.copyfile(root / file, work / file)
    for tree in ("src/csharp", "examples/csharp"):
        shutil.copytree(root / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copyfile(HERE.parents[1] / "specialize/Routes.cs", work / "examples/csharp/Program.cs")
    if version == "after":
        subprocess.run(["git", "apply", HERE / "trial.patch"], cwd=work, check=True)


def build(work, project, dest):
    subprocess.run(["dotnet", "build", project, "-c", "Release", "-o", dest,
                    "-v:q", "-p:UseSharedCompilation=false"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for version in ("before", "after"):
        dest = args.output.resolve() / version / "csharp"
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            prepare(args.root.resolve(), work, version)
            build(work, "examples/csharp", dest)
        options = json.loads((dest / "Example.runtimeconfig.json").read_text())["runtimeOptions"]
        if options["configProperties"]["System.GC.Server"] is not True:
            raise RuntimeError("expected server GC")
