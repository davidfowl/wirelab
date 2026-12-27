"""Keep only an offset across the call to the async helper."""
from pathlib import Path
import shutil
import subprocess
import sys

from .build import BEFORE, HOST, PIN, ROOT, change, compile_project, digest, require

DIRECT = """    ValueTask<ReadOnlyMemory<byte>> RequestLine(bool first)
    {
        int stop = -1;
        if (pos < end && TryBufferedLine(Limits.LineBytes, out stop, out var line)) return new(line);
        return FinishLine(stop, first);
    }

    async ValueTask<ReadOnlyMemory<byte>> FinishLine(int stop, bool first)
    {
        try
        {
            return await ReadMore(Limits.LineBytes, stop);"""


def build(root):
    base = subprocess.check_output(["git", "show", f"{PIN}:src/csharp/Server.cs"], cwd=ROOT, text=True)
    server = root / "tree/src/csharp/Server.cs"
    server.write_text(change(base, BEFORE, DIRECT))
    stock = root / "stock"
    pair = root / "pair"
    shutil.copytree(stock, pair / "stock")
    target = pair / "early"
    compile_project(server.parent / "Http11", target)
    for name in HOST:
        shutil.copy(stock / name, target)
    shutil.copytree(stock / "check", target / "check")
    shutil.copy(target / "Http11.dll", target / "check")
    library = digest(target / "Http11.dll")
    require(library == digest(target / "check/Http11.dll"), "check assembly")
    print("direct", digest(server), library, digest(target / "check/AllocationProbe.dll"))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
