"""Compile the pinned store and vary only Wire.Session's optimization flag."""
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from bench.csharp.early_tier import inspect
from bench.csharp.early_tier.build import ATTR, ROOT, change, compile_project, digest
from bench.csharp.early_tier.run import HOST, pins

PIN = "af1ead2198aa13c71e286088e3499e8ffdc15748"
METHOD = "    async Task Session(CancellationTokenSource timeout, Func<ServerApplication> createApplication)"


def early(source):
    return change(source, METHOD, f"    {ATTR}\n{METHOD}")


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    paths = ["global.json", "Directory.Build.props", "src/csharp",
             "comparison/boundary/csharp", "tests/library/csharp/DispatchProbe.cs"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    lib = tree / "src/csharp"
    compile_project(tree / "comparison/boundary/csharp", root / "stock")
    source = lib / "Server.cs"
    source.write_text(early(source.read_text()))
    print("Server.cs candidate", digest(source), flush=True)
    compile_project(lib / "Http11", root / "early")
    for name in HOST:
        shutil.copy(root / "stock" / name, root / "early")
    print(pins(root), flush=True)

    # Keep the same PE reader, including the stock-vs-stock negative control.
    template = "Inspect.cs.in"
    original = (inspect.HERE / template).read_text()
    (root / template).write_text(change(original, '"SocketWatch.Watch", "WriteSide.Try"', '"Wire.Session"'))
    with patch.object(inspect, "HERE", root):
        inspect.inspect(root)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
