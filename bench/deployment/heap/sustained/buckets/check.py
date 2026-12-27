"""Check listener refill boundaries and distinguish a reader that never grows."""
import argparse
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.csharp.idle_buffers.input.adaptive.check import check as echo
from .audit import once
from .build import APP, ARMS, build_probe

VARIANTS = (*ARMS, "fixed")


def build(work):
    out = work / "checks"
    out.mkdir()
    app = out / "Program.cs.in"
    source = once((APP / app.name).read_text(), "ValueTask.FromResult(response);",
                  "ValueTask.FromResult(request.Body.IsEmpty ? response : new HttpResponse(200, request.Body));")
    source = once(source, "using var listener", """AppContext.SetSwitch("Http11.PortableSockets",
    Environment.GetEnvironmentVariable("PROBE_PORTABLE") == "1");
using var listener""")
    anchor = "// One instance owns the unread bytes"
    probe = Path(__file__).with_name("Window.cs.in").read_text()
    for name in VARIANTS:
        edits = []
        program = source
        if name != "stock":
            edits.append(("Wire.cs", anchor, probe + "\n" + anchor))
            program = once(source, "await Boundary.Check();", "await ProbeWindow.Check();")
        if name == "fixed":
            edits.append(("Wire.cs", "end == input.Length &&", "end > input.Length &&"))
        app.write_text(program)
        root = work / "sources" / ("small" if name == "fixed" else name)
        build_probe(out / name, [app, APP / "Boundary.cs.in"], edits, root=root)


def check(work):
    for name in VARIANTS:
        dll = work / "checks" / name / "publish/Probe.dll"
        for portable in ("0", "1"):
            with patch.dict(os.environ, PROBE_PORTABLE=portable):
                echo(dll)
        print(name, "four field boundaries, two uploads and six pipelined GETs on each transport passed")
        if name == "stock":
            continue
        # Both versions can echo correctly. Require a specific disagreement
        # on the next refill, so a failed build or crash cannot pass.
        result = subprocess.run(["dotnet", dll, "check"], stdout=subprocess.PIPE, text=True, timeout=15)
        expected = 512 if name == "fixed" else 8192
        if result.returncode != int(name == "fixed") or result.stdout.splitlines() != ["511 512", f"512 {expected}"]:
            raise ValueError(f"unexpected {name} refill result {result.returncode} {result.stdout}")
        print(name, "suffix intact, next windows after 511 and 512 bytes:", 512, expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    (build if args.build else check)(args.work.resolve())
