"""Compare two ordinary native guarded refills. Preserve all earlier admission clocks."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..next_turn.build import PIN, seat
from ..one_waiter.capture import burst
from ..public_refill.capture import PHASES, prev, require
from .capture import observed
from .control import suspended

BASE, RETURN = "refill", "returning"
ARMS = (BASE, RETURN)
HELPER = """
// Give an owner that completed a reply one long reuse interval.
// Keep the oldest choice even if a younger silent peer could leave.
priv fn awaiting_reuse(used: u64, since: u64, now: u64) -> bool {
    used != 0 && (now < since || now - since < 400000000)
}
"""


def protect(room):
    change = seat.change
    room = change(room, "    let since = NEVER\n    for i in 0..table.seats.len()",
                  "    let since = NEVER\n    let used: u64 = 0\n    for i in 0..table.seats.len()")
    room = change(room, "            since = guest.since",
                  "            since = guest.since\n            used = guest.used")
    room = change(room, "if found is .Some(_) && protected_wait(since, moved, now)",
                  "if found is .Some(_) && (awaiting_reuse(used, since, now) || protected_wait(since, moved, now))")
    return change(room, "guest.since < NEVER && now >= guest.since + quiet {",
                  "guest.since < NEVER && now >= guest.since + quiet && !awaiting_reuse(guest.used, guest.since, now) {") + HELPER


def build(folder, arm):
    binary = folder/arm/"examples/blood/probe"
    binary.parent.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        root = seat.prepare(Path(tmp), BASE, PIN)
        if arm == RETURN:
            path = root/"src/blood/room.blood"
            path.write_text(protect(path.read_text()))
        for args in (["check"], ["lint"], ["build", "-o", binary]):
            subprocess.run(["blood", "--db", root.parent/"db", *args], cwd=root/"examples/blood", check=True)
    print(arm, sha256(binary.read_bytes()).hexdigest(), flush=True)


def points(reverse):
    rows = [(case, arm) for case in ("wake", "between", "one", *PHASES) for arm in ARMS]
    return rows[::-1] if reverse else rows


def run(folder, reverse):
    failed = False
    for test, arm in points(reverse):
        os.sched_setaffinity(0, {0, 1})
        binary = folder/arm/"examples/blood/probe"
        if test in ("wake", "between"):
            with suspended(test == "wake") as pause:
                row = observed(binary, "crowded")
            row.update(pause=pause)
            failed |= not row["passed"]
        else:
            if test == "one":
                row = dict(sha256=sha256(binary.read_bytes()).hexdigest(), **burst(binary, 24, 1))
                slots, waiting = 24, 1
            else:
                row = prev.collect(folder, (arm, test, False))
                slots = waiting = 8
            failed |= ("error" in row or row["closed"] != list(range(waiting)) or row["reused"] != slots
                       or any(c-a >= prev.WINDOW for a, _, c in row["stamps"]))
        print(json.dumps(dict(row, test=test, arm=arm), separators=(",", ":")), flush=True)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=("build", "first", "reverse"))
    args = parser.parse_args()
    if args.mode == "build":
        for name in ARMS:
            build(args.root.resolve(), name)
    else:
        require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0 and 1 with assertions")
        sys.exit(run(args.root.resolve(), args.mode == "reverse"))
