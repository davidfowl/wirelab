"""Repeat the two-order JIT census with the helper called only after the fields."""
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from ...heap import capture
from ..edit import edit


# Count the helper explicitly so its unexpected presence fails replay.
replace = capture.replace


def include_helper(source, old, new):
    return replace(source, old, new.replace('"ExchangeStep"', '"ExchangeStep" or "FinishExchange"'))


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with patch.object(capture, "edit", edit), patch.object(capture, "replace", include_helper):
        {"build": capture.build, "capture": capture.capture}[sys.argv[1]](Path(sys.argv[2]).resolve())
