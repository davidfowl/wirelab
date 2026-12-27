"""Reuse the §651 stock artifacts. Change one flag on the Watch loop only."""
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

from bench.csharp.early_tier import inspect
from bench.csharp.early_tier.build import ATTR, ROOT, change, compile_project
from bench.csharp.early_tier.run import HOST, pins
from bench.csharp.session_tier.build import PIN

ENTRY = "    void Watch(Batch batch)"


def build(base, root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    paths = ["global.json", "Directory.Build.props", "src/csharp", "tests/library/csharp/DispatchProbe.cs"]
    archive = subprocess.check_output(["git", "archive", PIN, *paths], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    (root / "stock").mkdir()
    for name in (*HOST, "Http11.dll", "Http11.pdb"):
        shutil.copy(base / "stock" / name, root / "stock")
    source = tree / "src/csharp/SocketWatch.cs"
    source.write_text(change(source.read_text(), ENTRY, f"    {ATTR}\n{ENTRY}"))
    compile_project(source.parent / "Http11", root / "early")
    for name in HOST:
        shutil.copy(root / "stock" / name, root / "early")
    print(pins(root), flush=True)
    template = "Inspect.cs.in"
    text = (inspect.HERE / template).read_text()
    (root / template).write_text(change(text, '"SocketWatch.Watch", "WriteSide.Try"', '"SocketWatch.Watch"'))
    with patch.object(inspect, "HERE", root):
        inspect.inspect(root)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
