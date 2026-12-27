"""Run ordinary native builds at an explicit eight-connection limit."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from tests.library.idle_slots import FULL
from ...clock.replay import require
from ...run import listener
from ..floor.fresh import exercise
from ..gap.identity import capture, cost
from ..run import launch
from .build import POLICIES

CONTROLS = ("crowded", "paired", "full", "idle", "silent", "started", "busy", "split")
COUNT = 128


def schedule():
    for block in range(2):
        def pairs(names):
            return names if block == 0 else names[::-1]

        for shifted in (False, True):
            for name in pairs(POLICIES):
                yield block, "shift" if shifted else "return", name
        for case in ("answered", "quiet", *CONTROLS, "cost"):
            for name in pairs(POLICIES[:2]):
                yield block, case, name


def execute(binary, block, case, name):
    if case in ("return", "shift"):
        return capture.run(binary, (block, False, name, "plain"), case == "shift")
    if case in ("answered", "quiet"):
        row = dict(passed=False)
        try:
            with listener(str(binary)) as (process, port):
                require(process.args[-2:] == ["0", "8"], "listener limits changed")
                exercise(port, case == "quiet", row)
            row["passed"] = True
        except (ValueError, OSError, AssertionError) as exc:
            row["error"] = str(exc) or type(exc).__name__
        return row
    if case == "cost":
        return cost.run(binary, 1, count=COUNT, server_cpu=1)
    load = "apart" if case in ("busy", "split") else "shared"
    return launch(binary, (block, case, load, "plain", name), [0, 1])


def passed(case, row):
    if case in ("return", "shift"):
        return all(w["passed"] for w in row["waves"])
    if case == "cost":
        return row["error"] is None
    return row["passed"]


def main(work, cost_only):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin CPUs 0,1")
    require(FULL["blood"] == ["0", "8"], "need full listener")
    os.sched_setaffinity(0, {0})
    failed = False
    for block, case, name in schedule():
        if cost_only and case != "cost":
            continue
        binary = work / name / "examples/blood/probe"
        result = execute(binary, block, case, name)
        result.update(block=block, case=case, policy=name, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= not passed(case, result)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cost-only", action="store_true")
    args = parser.parse_args()
    sys.exit(main(args.work.resolve(), args.cost_only))
