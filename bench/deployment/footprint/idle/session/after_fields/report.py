"""Replay the same paced gates on the later split's launch summaries."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..report import report

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    with patch.object(report, "HERE", Path(__file__).parent):
        report.report(root)
