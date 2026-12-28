"""Replay both memory and CPU gates against this variant's own pair."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..report import check_inputs, paced

HERE = Path(__file__).parent

if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    trace = Path(sys.argv[2]) if root else HERE.parents[5] / "spec/vigil/traces/idle_retry_reload.trace"
    check_inputs(root or HERE, trace.read_text())
    with patch.object(paced, 'HERE', HERE):
        paced.report(root)
