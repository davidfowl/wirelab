"""Build disposable stores and count the frames before and after one byte."""
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys

from ....first_fill.writer.reconnect.frames import capture as frames
from ....first_fill.writer.reconnect.frames.scratch.leases import replace
from ..edit import PIN, edit

BASE = Path(__file__).resolve().parents[3]
ARMS = ("stock", "step")


def schedule():
    for batch, arms in enumerate((ARMS, ARMS[::-1]), 1):
        for arm in arms:
            for width in ((0, 1) if batch == 1 else (1, 0)):
                yield batch, arm, bool(width), width


def build(root):
    sources = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", "comparison/boundary/csharp"])
    flags = ["-c", "Release", "--disable-build-servers", "-v:q", "-o"]
    for arm in ARMS:
        tree = root / arm / "tree"
        tree.mkdir(parents=True)
        subprocess.run(["tar", "-xC", tree], input=sources, check=True)
        edit(tree, arm)
        subprocess.run(["git", "apply", "-"], input=(BASE / "counters.patch").read_bytes(),
                       cwd=tree, check=True)
        subprocess.run(["dotnet", "publish", tree / "comparison/boundary/csharp", *flags,
                        root / arm / "host"], check=True)

    # Only the known method names below can reach the aggregate archive.
    tool = root / "tool"
    tool.mkdir()
    for name in ("Reader.csproj", "Buffers.cs"):
        shutil.copy(BASE / "Reader" / name, tool)
    shutil.copy(Path(frames.__file__).with_name("Waits.cs"), tool)
    decoder = (BASE.parent / "heap/Reader/Continuations.cs").read_text()
    decoder = replace(decoder, "static void Read", "static object Read")
    decoder = replace(decoder, "Console.WriteLine(JsonSerializer.Serialize(counts));", "return counts;")
    decoder = replace(decoder, '"RequestLine" or "Fill"', '"RequestLine" or "ReadMore" or "Fill" or "ExchangeStep"')
    (tool / "Continuations.cs").write_text(decoder)
    program = (BASE / "Reader/Program.cs").read_text()
    fields = "buffers = Buffers.Count(heap)"
    (tool / "Program.cs").write_text(replace(program, fields, fields +
        ", waits = Waits.Count(heap), frames = Continuations.Read(runtime, data)"))
    subprocess.run(["dotnet", "build", tool, *flags, root / "reader"], check=True)


def capture(root):
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    with (root / "frames.jsonl").open("x") as log:
        for case in schedule():
            print(*case, flush=True)
            row = frames.measure(root, *case)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    {"build": build, "capture": capture}[sys.argv[1]](Path(sys.argv[2]).resolve())
