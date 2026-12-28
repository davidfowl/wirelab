"""Audit the recordings against the proof, including expected failures."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ..one_waiter import replay as original
from ..return_seat.capture import problems
from . import boundary, capture

HERE = Path(__file__).parent
require = original.require
PINS = {
    "stock": "937f99ae204fde15e721baa6c30ddfa9207ae7565e0d62d3512ac73c153d9879",
    "refill": "ac8638a9d27e0647fcb6019608e4249e353f05de0f2b5b24d9905301564fca36",
    "veto": "ccbd92e0dff7394af43db5189ecb2e30292d9ed26453b9b2d12bb7bc43b44d9a",
}


def recorded(folder, name):
    with (folder/(name+".jsonl")).open() as lines:
        yield from map(json.loads, lines)


def identify(row, arm):
    require(row["arm"] == arm and row["sha256"] == PINS[arm], "wrong build")
    require("error" not in row, row.get("error"))


def observations(row):
    times = row["eof_ns"]
    require(len(times) == len(row["closed"]) and times == sorted(set(times)), "EOF observations")


def marks(row, order):
    arm = row["arm"]
    slots = row["slots"]
    scenario = {24: 1, 8: 2}[slots]
    verdict = "holds" if slots == 8 or arm == "refill" else "violates one_displaced"
    yield f'trace "{order} {arm} {slots} owners"'
    yield f"  from scenario {scenario} seed 0"
    yield f"  expect {verdict}"
    for client, stamp in zip(row["closed"], row["eof_ns"], strict=True):
        yield f"  closed({client+1}) {stamp}"


def audit(folder):
    projected = original.projection()
    # Use the existing checks with the hashes of these three native builds.
    with patch.object(original, "PINS", PINS):
        for order in ("forward", "reverse"):
            rows = recorded(folder, order)
            for point, row in zip(capture.schedule(order), rows, strict=True):
                kind, slots, waiting, arm = point
                identify(row, arm)
                require((row["kind"], row["slots"], row["waiting"]) == point[:3], "order")
                if kind == "handover":
                    original.handover(row, arm)
                    for phase in row["rows"]:
                        require(phase["observed"]["admission_ms"][-1] < 1000, "late arrival")
                elif kind == "return":
                    require(row["returning"] is True and not problems(row), "returning owner")
                    require(row["oldest"] + 120_000_000 <= row["awake"] <= row["attempt"]
                            < row["put"] < row["verified"] < row["end"], "return clock")
                else:
                    excess = original.audit(row, (slots, waiting, arm), projected)
                    require(arm != "refill" or excess == 0, "extra retirement")
                    observations(row)
                    if slots in (8, 24) and waiting == 1:
                        yield from marks(row, order)
    for (arm, waiting), row in zip(boundary.CASES, recorded(folder, "boundary"), strict=True):
        identify(row, arm)
        require(row["waiting"] == waiting and row["slots"] == (512 if waiting else 8), "boundary")
        boundary.check(row)
        if waiting:
            observations(row)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    print("\n".join(audit(path)))
