"""Check the ordinary hosts at their measured GC settings, outside timing."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.scratch.native.check import PAYLOAD, eof, fields
from ...projected_store.control import check as store_check
from ...report import require
from .run import artifacts, base, SETTINGS
from .report import read


def check(root):
    require(__debug__ and not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_")) for k in os.environ),
            "assertions and clean runtime settings")
    read(root)
    pins = artifacts(root)
    cases = list(eof.cuts())
    for arm, directory in (("stock", "stock"), ("combined2", "combined")):
        binary = root / f"{directory}-ordinary/app/Store"
        with patch.dict(os.environ, {"DOTNET_" + k: hex(v) for k, v in SETTINGS[arm].items()}):
            store_check(binary)
            with base.host(root / directory, "stock", False), patch.object(eof, "BODY", PAYLOAD):
                base.store(base.PORT, PAYLOAD)
                for case in cases:
                    eof.probe(base.PORT, *case)
                print(arm, len(cases), "EOF cases,", fields(base.PORT), "field and reuse GETs")
    require(pins == artifacts(root), "changed inputs")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
