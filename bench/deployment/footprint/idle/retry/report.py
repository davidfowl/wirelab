"""Replay the paced gates and bind the two controlled traces to their input DLLs."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.scratch.native import report as paced

HERE = Path(__file__).parent
TRACE = HERE.parents[4] / 'vigil/traces/idle_retry.trace'


def check_inputs(root, trace):
    with (root / 'trials.jsonl').open() as stream:
        pins = json.loads(next(stream))
    recorded = [line for line in trace.splitlines() if "Http11.dll sha256" in line]
    expected = [f"-- {name} Http11.dll sha256 {pins[arm + '/jit/Http11.dll']}"
                for name, arm in (('stock', 'stock'), ('retry', 'scratch'))]
    if recorded != expected:
        raise ValueError("retry traces differ from the measured compiler inputs")


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    trace = Path(sys.argv[2]) if root else TRACE
    check_inputs(root or HERE, trace.read_text())
    with patch.object(paced, 'HERE', HERE):
        paced.report(root)
