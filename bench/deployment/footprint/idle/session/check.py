"""Run consumer checks on each native compiler's measured input DLL."""
from pathlib import Path
import resource
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.window import check as consumers
from .edit import PIN

EXTRA = ("listener-stop", "metrics", "request-body", "body-budget", "response-deadline",
         "write-lifetime", "async-response", "response-writer", "server-handoff-lifetime",
         "response-edges", "early-hints", "watch")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if consumers.PIN != PIN:
        raise ValueError("consumer revision changed")
    with TemporaryDirectory() as tmp, patch.object(consumers, "MODES", consumers.MODES + EXTRA):
        consumers.check(Path(sys.argv[1]).resolve(), Path(tmp))
