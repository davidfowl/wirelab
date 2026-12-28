"""Run the existing EOF and reuse checks against the exact hosts in the local measurement."""
from pathlib import Path
import sys
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.scratch.native import check as native
from .report import check, turnover
from .run import ARMS, artifacts


def verify(folder, *, same_library=False):
    pins, rows = turnover.base.read(folder / "trials.jsonl")
    check(pins, rows, folder, same_library=same_library)
    with patch.multiple(native, ARMS=ARMS, artifacts=artifacts):
        native.check(folder)
    return rows


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
