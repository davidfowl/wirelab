"""Use the four-CPU worker diagnostic placement for one staged burst per arm."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path

from . import direct_marks, fan_marks, placement, relay_marks
from ..gates import require

MASK = [0, 1, 2, 3]
ARMS = {"hint": fan_marks, "transfer": direct_marks}


def run(binary, arm):
    info = dict(arm=arm, server=ARMS[arm].PIN)

    def observe(when, proc):
        info[when] = dict(client=placement.affinity(os.getpid()), server=placement.affinity(proc.pid))

    try:
        require(sha256(binary.read_bytes()).hexdigest() == info["server"], "binary")
        info.update(relay_marks.exercise(binary, observe=observe))
        require(sha256(binary.read_bytes()).hexdigest() == info["server"], "binary changed")
    except (AssertionError, OSError, RuntimeError, ValueError) as exc:
        info["failure"] = repr(exc)
    return info


def order(reverse):
    return list(reversed(ARMS)) if reverse else list(ARMS)


def capture(path, binaries, reverse):
    require(__debug__ and sorted(os.sched_getaffinity(0)) == MASK, "unexpected CPUs")
    with path.open("x") as out:
        for arm in order(reverse):
            row = run(binaries[arm], arm)
            print(json.dumps(row), file=out, flush=True)


def replay(lines, reverse):
    missed = 0
    for line, arm in zip(lines, order(reverse), strict=True):
        row = json.loads(line)
        require("failure" not in row and row["arm"] == arm, "failed fixture or wrong order")
        for when in ("stopped", "after"):
            require(row[when] == dict(client=[MASK], server=[MASK]), "placement")
        print(arm)
        missed |= ARMS[arm].replay(row)
    return missed


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("HINT", "TRANSFER"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, dict(zip(ARMS, args.capture, strict=True)), args.reverse)
    raise SystemExit(replay(args.path.read_text().splitlines(), args.reverse))
