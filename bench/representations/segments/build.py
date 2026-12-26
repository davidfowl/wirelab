"""Build two release consumers, then separate copies with the existing GC meter."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.once.alloc import CS
from bench.representations.once.selected import edit


def build(root, dest, meter):
    with TemporaryDirectory() as temp:
        work = Path(temp)
        shutil.copyfile(root / "global.json", work / "global.json")
        for path in ("src/csharp", "examples/csharp"):
            shutil.copytree(root / path, work / path, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copyfile(Path(__file__).resolve().parents[1] / "specialize/Routes.cs",
                        work / "examples/csharp/Program.cs")
        if meter:
            server = work / "src/csharp/Server.cs"
            marker = "                if (!await app.RespondAsync("
            edit(server, marker, "                Meter.Visit();\n" + marker)
            with server.open("a") as f:
                f.write(CS)
        subprocess.run(["dotnet", "build", "examples/csharp", "-c", "Release",
                        "-o", dest / "csharp"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    for meter in (False, True):
        folder = args.output.resolve()
        if meter:
            folder /= "meter"
        for label, source in (("before", args.baseline.resolve()), ("after", Path.cwd())):
            build(source, folder / label, meter)
