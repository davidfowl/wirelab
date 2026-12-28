"""Replay the existing boundary checks on the same four measured Store builds."""
from pathlib import Path
import sys
from unittest.mock import patch

from . import report
from .... import run
from ....first_fill.writer.reconnect.frames.scratch.native.check import PAYLOAD, eof, fields
from ....report import require


def check(root):
    require(__debug__, "enable response checks")
    header, _ = report.read(root)
    cases = list(eof.cuts())
    for arm in ("stock", "scoped"):
        for engine in ("jit", "aot"):
            cmd = ["dotnet", root / arm / "jit/Store.dll"] if engine == "jit" else [root / arm / "Store"]
            with run.port_lock(run.PORT), run.child([*cmd, str(run.PORT), "1024"]) as proc:
                run.ready(proc)
                run.store(run.PORT, PAYLOAD)
                with patch.object(eof, "BODY", PAYLOAD):
                    for case in cases:
                        eof.probe(run.PORT, *case)
                print(arm, engine, len(cases), "EOF cases,", fields(run.PORT), "field and reuse GETs")
    require(report.capture.pins(root) == header["builds"], "changed inputs")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
