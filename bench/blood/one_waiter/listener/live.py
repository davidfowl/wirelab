"""Repeat default and small listener pressure cases on a native Blood example."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path

from ..capture import burst, require, run
from ..replay import sockets

SMALL = [(n, w) for n in (8, 16, 24) for w in range(3)]
CASES = tuple(dict.fromkeys([*SMALL, *run.CASES]))


def capture(binary, cases):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    digest = sha256(binary.read_bytes()).hexdigest()
    failed = False
    for slots, waiting in cases:
        row = dict(sha256=digest, slots=slots, waiting=waiting)
        try:
            row.update(burst(binary, slots, waiting))
            sockets(row, slots, waiting)
            require(row["closed"] == list(range(waiting)) and row["reused"] == slots, "extra retirement")
        except (AssertionError, OSError, ValueError) as error:
            row["error"] = f"{type(error).__name__}: {error}"
            failed = True
        print(json.dumps(row, separators=(",", ":")), flush=True)
        require(sha256(binary.read_bytes()).hexdigest() == digest, "changed binary")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--case", type=int, nargs=2, metavar=("SLOTS", "WAITERS"))
    args = parser.parse_args()
    cases = CASES
    if args.case:
        if tuple(args.case) not in cases:
            parser.error("unknown case")
        cases = [tuple(args.case)]
    raise SystemExit(capture(args.binary.resolve(), cases))
