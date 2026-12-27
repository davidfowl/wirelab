"""Compile only disposable .NET 11 Linux x64 stores."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys

from bench.scale.kestrel.dated.build import ROOT, change, compile_project, digest

PIN = "7780e93ade2d29589a2a9755e9f2a10ecd697933"
HERE = Path(__file__).resolve().parent
MODES = ("stock", "stack", "split", "shift")


def transform(original, mode):
    start = original.index("                    pair ??=")
    end = original.index("\n                }", start)
    modified = change(original, original[start:end],
                      "                    sent = StackPair.Send(Stream.Socket, one, two, out status);")
    modified = change(modified, "        ArraySegment<byte>[]? pair;\n", "")
    helper = (HERE / "Send.cs.in").read_text()
    marker = "        Vector* vectors ="
    if mode == "split":
        # First return 13 head bytes. Eventually return across the seam.
        helper = change(helper, marker, """        if (head.Length > 13)
        {
            head = head[..13];
            body = default;
        }
        else body = body[..Math.Min(body.Length, 19)];
""" + marker)
    elif mode == "shift":
        helper = change(helper, marker, "        body = body[1..];\n" + marker)
    elif mode != "stack":
        raise ValueError(mode)
    return modified + "\n" + helper


def build(root):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("Linux x64 only")
    tree = root / "tree"
    tree.mkdir(parents=True)
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props"]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    app = tree / "comparison/boundary/csharp"
    lib = tree / "src/csharp"
    path = lib / "SocketWatch.cs"
    original = path.read_text()
    compile_project(app, root / "stock")
    (app / "Program.cs").write_text((HERE / "Check.cs.in").read_text())
    compile_project(app, root / "check")
    project = lib / "Http11/Http11.csproj"
    project.write_text(change(project.read_text(), "<PropertyGroup>",
                              "<PropertyGroup><AllowUnsafeBlocks>true</AllowUnsafeBlocks>"))
    for mode in MODES[1:]:
        path.write_text(transform(original, mode))
        compile_project(lib / "Http11", root / mode)
        for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
            shutil.copy(root / "stock" / name, root / mode)
    for mode in MODES:
        print(mode, digest(root / mode / "Http11.dll"))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
