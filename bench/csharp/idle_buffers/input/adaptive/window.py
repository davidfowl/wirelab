"""Reject a permanently small read window even if the socket checks pass."""
from pathlib import Path
import subprocess
import sys

from ...build import build_probe
from .build import ADAPTIVE

HERE = Path(__file__).parent


def check(work):
    work.mkdir(parents=True)
    app = work / "Program.cs.in"
    app.write_text("await ProbeWindow.Check();\n")
    anchor = "// One instance owns the unread bytes"
    probe = ("Wire.cs", anchor, (HERE / "Window.cs.in").read_text() + "\n" + anchor)
    for kind, expected in (("adaptive", 8192), ("fixed", 512)):
        edits = [*ADAPTIVE, probe]
        if kind == "fixed":
            edits.append(("Wire.cs", "end == input.Length &&", "end > input.Length &&"))
        tree = work / kind
        build_probe(tree, [app], edits)
        run = subprocess.run(["dotnet", tree / "publish/Probe.dll"], text=True,
                             stdout=subprocess.PIPE, timeout=15)
        if run.returncode != int(kind == "fixed") or run.stdout.splitlines() != ["511 512", f"512 {expected}"]:
            raise ValueError(f"unexpected {kind} refill result {run.returncode} {run.stdout}")
        print(kind, "after consuming 511 and 512 bytes:", 512, expected)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
