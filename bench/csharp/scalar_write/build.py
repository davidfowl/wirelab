"""Build four libraries, sharing the same Release store and control drivers."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

HERE = Path(__file__).resolve().parent
PIN = "5889ebf398f05d94a352f2fd0702be18a76c24c4"
ARMS = ("stock", "scalar", "split", "repeat")


def build(root):
    root.mkdir()
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props"]
        data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
        subprocess.run(["tar", "-xC", tree], input=data, check=True)
        app = tree / "comparison/boundary/csharp"
        lib = tree / "src/csharp"
        path = lib / "SocketWatch.cs"
        compile_project(app, root / "stock")
        for name, folder in (("pair", HERE.parent / "stack_pair"), ("check", HERE)):
            (app / "Program.cs").write_bytes((folder / "Check.cs.in").read_bytes())
            compile_project(app, root / name)
        subprocess.run(["git", "apply", HERE / "candidate.patch"], cwd=tree, check=True)
        for arm in ARMS[1:]:
            if arm == "split":
                path.write_text(change(path.read_text(), "Socket.Send(from.Span,",
                                       "Socket.Send(from.Span[..Math.Min(13, from.Length)],"))
            elif arm == "repeat":
                path.write_text(change(path.read_text(), "from = from[sent..];",
                                       "from = from[(sent - 1)..];"))
            compile_project(lib / "Http11", root / arm)
            for file in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
                shutil.copy(root / "stock" / file, root / arm)
        for arm in ARMS:
            print(arm, digest(root / arm / "Http11.dll"))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
