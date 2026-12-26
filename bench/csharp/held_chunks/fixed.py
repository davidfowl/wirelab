"""Check fixed writes at the 64 KiB bucket boundary with the held-write probe."""
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from . import run


def check(work, unconditional):
    # Use the same transport, event listener and cancellation schedules as
    # the chunk comparison. A fixed write needs no trailing delimiter.
    probe = work / "probe"
    probe.mkdir()
    for source in run.HERE.glob("*.cs.in"):
        shutil.copy(source, probe)
    shutil.copy(run.HERE.parent / "AllocationProbe.csproj", work)
    program = probe / "Program.cs.in"
    run.change(program, '"chunk", "fixed", "borrow"', '"fixed"')
    run.change(program, "65528, 65529, 65530, 65531", "65536")

    root = run.ROOT
    if unconditional:
        root = work / "mutant"
        lib = root / "src/csharp"
        shutil.copytree(run.ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copy(run.ROOT / "global.json", root)
        run.change(lib / "ResponseBuffer.cs", "checked(length + (chunked ? 2 : 0))",
                   "checked(length + 2)")

    build = work / "build"
    build.mkdir()
    with patch.object(run, "HERE", probe), patch.object(run, "ROOT", root):
        run.capture(build, "aligned", work)

    # The pinned runtime rounds a 65,538-byte request up to 128 KiB.
    # Require the exact mutation effect, including balanced final returns.
    total = 8 * (131072 if unconditional else 65536)
    expected = [run.HEADER,
                f"fixed,65536,1,0,{total},{total},0,{total},0",
                f"fixed,65536,0,0,{total},{total},0,{total},8"]
    rows = (work / "aligned.csv").read_text().splitlines()
    if rows != expected:
        raise AssertionError((rows, expected))
    print("Unconditional reservation" if unconditional else "Production",
          "held", total, "bytes across eight fixed writes with and without cancellation")


if __name__ == "__main__":
    for unconditional in (False, True):
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder), unconditional)
