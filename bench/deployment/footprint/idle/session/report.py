"""Replay the existing 1 KiB prompt comparison using the local archive."""
from pathlib import Path
import sys
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.scratch.native import report

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    with patch.object(report, "HERE", Path(__file__).parent):
        report.report(root)
