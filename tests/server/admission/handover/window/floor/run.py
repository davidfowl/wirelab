"""Run the existing admission schedules on disposable native Blood builds."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

from ...clock.replay import require
from ...run import listener
from ..gap.identity import capture
from ..run import launch

CASES = ("crowded", "paired", "full", "idle", "silent", "started", "busy", "split")
POLICIES = ("current", "floor")


def schedule(group):
    if group == "return":
        # Keep the original current and gap controls from the same
        # revision. Repeat both schedules with the new listener.
        items = [(shifted, busy, kind) for shifted in (False, True)
                 for busy in (False, True) for kind in ("probe", "plain")]
    elif group == "fresh":
        items = [(silent, policy) for silent in (False, True) for policy in POLICIES]
    else:
        require(group == "controls", "unknown schedule")
        items = [(case, "shared") for case in CASES]
        items.extend([("crowded", "competing"), ("busy", "apart"), ("split", "apart")])
    for block in range(2):
        for item in items if block == 0 else reversed(items):
            yield block, *item


def execute(work, group, point, cpus):
    block = point[0]
    policy = point[2] if group == "fresh" else "floor"
    kind = point[3] if group == "return" else "plain"
    binary = work / policy / kind / "examples/blood/probe"
    if group == "return":
        _, shifted, busy, _ = point
        row = capture.run(binary, (block, busy, policy, kind), shifted)
        row.update(shifted=shifted, passed=all(w["passed"] for w in row["waves"]))
    elif group == "fresh":
        from .fresh import exercise
        row = dict(block=block, silent=point[1], policy=policy, passed=False)
        try:
            with listener(str(binary)) as (_, port):
                exercise(port, point[1], row)
            row["passed"] = True
        except (AssertionError, OSError, ValueError) as exc:
            row["error"] = str(exc) or type(exc).__name__
    else:
        row = launch(binary, (*point, kind, policy), cpus)
    return dict(row, cpus=cpus, sha256=sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("group", choices=("return", "fresh", "controls"))
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(__debug__ and len(cpus) == 2, "need two CPUs and assertions")
    os.sched_setaffinity(0, {cpus[0]})
    failed = False
    for point in schedule(args.group):
        result = execute(args.work.resolve(), args.group, point, cpus)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= not result["passed"]
    raise SystemExit(int(failed))
