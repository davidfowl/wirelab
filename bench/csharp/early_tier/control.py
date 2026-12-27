"""Check actual entry tiers during a blocking callback, outside the timed store launches."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.csharp import dispatch
from .build import ARMS, digest

TARGETS = ("SocketWatch:Watch(", "WriteSide:Try(", "ReadSide:Try(")


def run(root):
    for arm in ARMS:
        folder = root / arm / "check"
        library = digest(folder / "Http11.dll")
        if library != digest(root / arm / "Http11.dll"):
            raise ValueError("probe library mismatch")
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "jit.txt"
            with patch.dict(os.environ, DOTNET_JitDisasm="Watch Try", DOTNET_JitDisasmAssemblies="Http11",
                            DOTNET_JitStdOutFile=str(out)):
                row = dispatch.measure(folder / "Inspect.dll", "single", "handler", "sync", 8, 2000)
            listings = [line for line in out.read_text().splitlines() if "Assembly listing for method" in line
                        and any(t in line for t in TARGETS)]
        print(json.dumps(dict(arm=arm, library=library, dispatch=row, listings=listings),
                         separators=(",", ":")), flush=True)
        if row["complete"] != 8 or row["pending"] != 0 or row["observed_ms"] < 2000:
            raise ValueError("blocked probe")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
