"""Keep the exact eight-slot return, handover, split and cost controls on the refill binary."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from ....clock.replay import require
from ..run import execute, passed, schedule as original


def schedule(name):
    for block, case, policy in original():
        if policy == "bounded":
            yield block, case, name


def run(work, name):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin client and server to CPUs 0,1")
    os.sched_setaffinity(0, {0})
    binary = work / name / "examples/blood/probe"
    failed = False
    for block, case, name in schedule(name):
        row = execute(binary, block, case, name)
        row.update(block=block, case=case, policy=name, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not passed(case, row)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--wide", action="store_true")
    args = parser.parse_args()
    sys.exit(run(args.work.resolve(), "wide" if args.wide else "refill"))
