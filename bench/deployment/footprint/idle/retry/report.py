"""Replay the paced gates and bind the two controlled traces to their input DLLs."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ...first_fill.writer.reconnect.frames.scratch.native import report as paced

HERE = Path(__file__).parent
TRACE = HERE.parents[4] / 'spec/vigil/traces/idle_retry.trace'


def check_inputs(root, trace):
    with (root / 'trials.jsonl').open() as stream:
        pins = json.loads(next(stream))
    recorded = [line for line in trace.splitlines() if "Http11.dll sha256" in line]
    expected = [f"-- {name} Http11.dll sha256 {pins[arm + '/jit/Http11.dll']}"
                for name, arm in (('stock', 'stock'), ('retry', 'scratch'))]
    if recorded != expected:
        raise ValueError("retry traces differ from the measured compiler inputs")


def replay(here, recorded, root=None, trace=None):
    if (root is None) != (trace is None):
        raise ValueError("provide both the live build directory and the corresponding trace")
    check_inputs(root or here, (trace or recorded).read_text())
    with patch.object(paced, "HERE", here):
        paced.report(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--common", action="store_true")
    parser.add_argument("root", nargs="?", type=Path)
    parser.add_argument("trace", nargs="?", type=Path)
    args = parser.parse_args()
    if args.common:
        replay(HERE / "common", TRACE.with_name("idle_retry_common.trace"), args.root, args.trace)
    else:
        replay(HERE, TRACE, args.root, args.trace)
