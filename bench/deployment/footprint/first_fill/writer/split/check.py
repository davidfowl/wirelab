"""Check the four timed hosts and both compiled first-read pairs after timing."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ... import native
from ...checked import bridge
from ...checked.native import check
from ..growth.run import PAYLOAD
from .run import BUILDS, artifacts, baseline


def measured(root):
    pins = artifacts(root)
    for name in ("trials.jsonl", "probe.jsonl"):
        with (root / name).open() as log:
            if pins != json.loads(next(log)):
                raise ValueError(f"files differ from {name}")
    return pins


def replay(root):
    if not __debug__:
        raise RuntimeError("enable response assertions")
    pins = measured(root)
    with patch.object(native, "BUILDS", BUILDS):
        native.check(root)
    cases = list(check.cuts())
    with patch.object(check, "BODY", PAYLOAD):
        for arm in BUILDS:
            with baseline.host(root / arm, "stock", False):
                check.store(baseline.PORT, PAYLOAD)
                for case in cases:
                    check.probe(baseline.PORT, *case)
            print(arm, len(cases), "1 KiB EOF cases passed", flush=True)
    for left, right in (("stock", "read"), ("writer", "both")):
        print("first read", left, right, flush=True)
        bridge.main(*(root / name / "jit/Http11.dll" for name in (left, right)))
    if artifacts(root) != pins:
        raise ValueError("changed artifacts")
    return pins


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
