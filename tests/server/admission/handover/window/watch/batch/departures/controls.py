"""Repeat the second-waiter negative controls on this build revision."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from ...run import execute, passed, require, schedule


def points():
    for block, case, name in schedule():
        if name in ("current", "long") and case in ("return", "shift"):
            yield block, case, name


def run(work):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    os.sched_setaffinity(0, {0})
    failed = False
    for block, case, name in points():
        binary = work / name / "examples/blood/probe"
        row = execute(binary, block, case, name)
        row.update(block=block, case=case, policy=name, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not passed(case, row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]).resolve()))
