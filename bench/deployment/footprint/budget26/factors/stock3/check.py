"""Recheck the unchanged application with and without the host setting."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ....after_drain.eof.native.check import require, verify
from .capture import ARMS, BUILDS, run


def check(root):
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_")) for k in os.environ),
            "unexpected GC override")
    for arm in ARMS[:2]:
        print(arm, flush=True)
        with patch.dict(os.environ, run.settings(arm)):
            verify(root, builds=BUILDS)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
