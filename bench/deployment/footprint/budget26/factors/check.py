"""Check each ordinary Native AOT store under both Gen 0 settings."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

from tests.interop import server
from ...first_fill.writer.reconnect.frames.scratch.native.check import PAYLOAD, eof, fields
from ...projected_store.control import check as store_check
from ...report import require
from ..run import SETTINGS, digest


def check(root):
    require(__debug__ and not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_")) for k in os.environ),
            "assertions and clean runtime settings")
    binaries = {arm: root / f"{arm}-ordinary/app/Store"
                for arm in ("stock", "projected", "library", "combined")}
    pins = {arm: digest(binary) for arm, binary in binaries.items()}
    require(len(set(pins.values())) == len(binaries), "expected four distinct binaries")
    cases = list(eof.cuts())
    port = eof.baseline.PORT
    for arm, binary in binaries.items():
        for label, settings in (("default", {}), ("2 MiB", SETTINGS["two"])):
            with patch.dict(os.environ, {"DOTNET_" + k: hex(v) for k, v in settings.items()}):
                store_check(binary)
                with server([binary, str(port), "1024"], port), patch.object(eof, "BODY", PAYLOAD):
                    eof.store(port, PAYLOAD)
                    for case in cases:
                        eof.probe(port, *case)
                    print(arm, label, len(cases), "EOF cases,", fields(port), "field and reuse GETs")
    require(pins == {arm: digest(binary) for arm, binary in binaries.items()}, "changed inputs")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
