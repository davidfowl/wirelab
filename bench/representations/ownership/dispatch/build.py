"""Compile one additional retained-body control route on both source versions."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.lifetime.csharp.build import prepare
from bench.representations.once.alloc import CS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def build(output, mode, builds=("before", "after", "reuse")):
    for name in builds:
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            prepare(ROOT, work, "before")
            if name != "before":
                patch = HERE / "reuse.patch" if name == "reuse" else HERE.parent / "direct.patch"
                subprocess.run(["git", "apply", patch], cwd=work, check=True)
            project = work / "examples/csharp"
            source = project / "Program.cs"
            if mode == "meter":
                server = work / "src/csharp/Server.cs"
                text = server.read_text()
                point = "                if (LastReply(close || allowed,"
                if text.count(point) != 1:
                    raise ValueError("allocation boundary changed")
                server.write_text(text.replace(point, "                Meter.Visit();\n" + point) + CS)
            if mode in ("socket", "meter"):
                text = source.read_text()
                point = '    Endpoint.Borrowed("POST", "/echo",'
                if text.count(point) != 1:
                    raise ValueError("route insertion point changed")
                text = text.replace(point, '''    Endpoint.Buffered("POST", "/retained", HeaderProjection.None,
        (request, _) => new(new HttpResponse(200, request.Body)), maxBodyBytes: 4096),
''' + point)
                source.write_text(text)
                dest = output / name / ("csharp" if mode == "socket" else "meter")
            else:
                shutil.copyfile(HERE / "Suspended.cs", source)
                shutil.copyfile(ROOT / "tests/library/csharp/TestConnection.cs", project / "TestConnection.cs")
                dest = output / name / "suspended"
            subprocess.run(["dotnet", "build", project, "-c", "Release", "-o", dest, "-v:q",
                            "-p:AllowUnsafeBlocks=false", "-p:UseSharedCompilation=false"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=("socket", "suspended", "meter"))
    args = parser.parse_args()
    build(args.output.resolve(), args.mode)
