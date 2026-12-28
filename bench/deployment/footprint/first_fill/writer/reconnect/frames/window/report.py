"""Replay the same predeclared comparisons as the growth study with this arm's archive."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..scratch.native import prefixes, report

HERE = Path(__file__).parent


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    with patch.object(report, "HERE", HERE):
        report.report(folder)
        prefixes.show(folder)
