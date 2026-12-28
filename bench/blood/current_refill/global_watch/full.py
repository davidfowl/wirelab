"""Replay the same full listener oracle on the candidate only, plus wider bursts."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path

from ..queue_full import sockets, trial, require


def plan(reverse):
    cases = [(count, waiting) for waiting in (0, 1, 8, 65) for count in (1, 2, 4)]
    return cases[::-1] if reverse else cases


def capture(path, binary, digest, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0,1")
    with path.open("x") as stream:
        for count, waiting in plan(reverse):
            require(sha256(binary.read_bytes()).hexdigest() == digest, "changed build")
            row = dict(sha256=digest, slots=512, waiting=waiting, count=count)
            try:
                row.update(trial(binary, count, waiting))
            except (ValueError, AssertionError, OSError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
    require(sha256(binary.read_bytes()).hexdigest() == digest, "changed build")


def replay(lines, digest, reverse):
    failed = False
    for line, (count, waiting) in zip(lines, plan(reverse), strict=True):
        r = json.loads(line)
        require((r["count"], r["waiting"], r["slots"], r["sha256"]) ==
                (count, waiting, 512, digest), "order or build")
        if "failure" in r:
            failed = True
            print(count, waiting, r["failure"])
            continue
        last = max((end-start for start, _, end in r["stamps"]), default=0)
        try:
            sockets(r, 512, waiting)
            require(r["closed"] == list(range(waiting)) and r["reused"] == 512, "extra closures")
            reason = "pass"
        except ValueError as error:
            failed = True
            reason = str(error)
        print(count, waiting, len(r["closed"]), r["reused"], round(last / 1e6, 3), reason)
    return int(failed)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--capture", type=Path)
    p.add_argument("--sha256", required=True)
    p.add_argument("--reverse", action="store_true")
    args = p.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve(), args.sha256, args.reverse)
    with args.path.open() as stream:
        raise SystemExit(replay(stream, args.sha256, args.reverse))
