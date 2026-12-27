"""Keep the dispatch window, socket warmups and independent release path."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
from unittest.mock import patch

from bench.csharp import dispatch
from .build import ARMS, digest

DISABLE = "BENCH_NO_STANDBY"


def plan(quick=False):
    for arm in ARMS:
        cases = [("single", "handler", "sync")] if quick else product(
            ("default", "single"), dispatch.PHASES, ("async", "sync"))
        for runtime, phase, mode in cases:
            yield arm, runtime, phase, mode, False
    for phase in dispatch.PHASES[:1] if quick else dispatch.PHASES:
        yield "vote", "single", phase, "sync", True


def check(rows, quick=False):
    ids, stalled = {}, 0
    for spec, row in zip(plan(quick), rows, strict=True):
        arm, runtime, phase, mode, disabled = spec
        if (row["arm"], row["runtime"], row["phase"], row["wait"], row["disabled"]) != spec:
            raise ValueError("schedule")
        if ids.setdefault(arm, row["library"]) != row["library"]:
            raise ValueError("changed library")
        if (row["probes"] != 8 or row["window_ms"] != 2000 or row["observed_ms"] < 2000 or
                not 0 <= row["complete"] <= 8 or row["complete"] + row["pending"] != 8):
            raise ValueError("deadline")
        if disabled:
            stalled += row["pending"]
        elif row["pending"]:
            raise ValueError("unrelated response stalled")
    if ids["stock"] == ids["vote"] or stalled == 0:
        raise ValueError("control missed")
    return stalled


def run(root, quick):
    if any(k in os.environ for k in (dispatch.INLINE, dispatch.LOOPS, DISABLE)):
        raise ValueError("unset overrides")
    rows = []
    for arm, runtime, phase, mode, disabled in plan(quick):
        folder = root / arm / "control"
        library = digest(folder / "Http11.dll")
        if library != digest(root / arm / "Http11.dll"):
            raise ValueError("control DLL mismatch")
        with patch.dict(os.environ, {DISABLE: str(int(disabled))}):
            sample = dispatch.measure(folder / "Store.dll", runtime, phase, mode, 8, 2000)
        row = dict(arm=arm, disabled=disabled, library=library, **sample)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        rows.append(row)
    check(rows, quick)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    run(args.root.resolve(), args.quick)
