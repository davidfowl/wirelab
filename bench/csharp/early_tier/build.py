"""Compile the original store, then vary two method implementation flags only."""
from pathlib import Path
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "2164d6013c05ae68da8fdc894a9d5766e6bee9d7"
HERE = Path(__file__).resolve().parent
ARMS = ("stock", "early")
ATTR = "[System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.AggressiveOptimization)]"


def early(src):
    start, writer = src.split("    internal sealed class WriteSide(")
    watch = "    void Watch(Batch batch)"
    send = "        protected override bool Try(out int count, out Exception? error)"
    return (change(start, watch, f"    {ATTR}\n{watch}") + "    internal sealed class WriteSide(" +
            change(writer, send, f"        {ATTR}\n{send}"))


def build(root):
    tree = root / "tree"
    tree.mkdir(parents=True)
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props",
             "tests/library/csharp/DispatchProbe.cs"]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app = tree / "comparison/boundary/csharp"
    lib = tree / "src/csharp"
    compile_project(app, root / "stock")
    path = lib / "SocketWatch.cs"
    path.write_text(early(path.read_text()))
    print("source", digest(path), flush=True)
    compile_project(lib / "Http11", root / "early")
    for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
        shutil.copy(root / "stock" / name, root / "early")
    for arm in ARMS:
        print(arm, digest(root / arm / "Http11.dll"), digest(root / arm / "Store.dll"), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
