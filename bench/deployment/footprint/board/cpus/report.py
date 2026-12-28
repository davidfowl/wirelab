"""Separate time before write from time spent writing and waiting for replies."""
from itertools import combinations_with_replacement
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from .. import report as board
from ..report import factors, native
from ...budget26.paced import run as paced
from .capture import ARMS, HERE, MODES, PEERS, SERVER, WAVES, pace, placement, require, schedule

capacity = native.capacity


def validate(pins, rows, seen=None):
    for row, plan in zip(rows, schedule(), strict=True):
        require((row["batch"], row["arm"], row["mode"]) == plan, "order")
        require(row["processors"] == len(SERVER) and row["gomaxprocs"] == MODES[plan[2]][1],
                "processor count")
    # Reuse the turnover checks including the time between reuse and EOF.
    # Only the 1,000-sender half of the previous schedule runs here.
    jobs = native.capture.jobs

    def full_width(mode, *, arms):
        return (job for job in jobs(mode, arms=arms) if job[2] == PEERS)

    windows = {}
    if seen is None:
        seen = set()
    with (patch.object(native.capture, "jobs", full_width),
          patch.object(native.capture, "validate", board.capture.validate)):
        for mode in MODES:
            trials = [r for r in rows if r["mode"] == mode]
            with placement(mode):
                windows[mode] = native.validate(pins, trials, seen=seen, arms=ARMS, builds=ARMS[:2])
    return windows


def orders():
    # Replace the distinct timestamps by their zero-based ranks. Keep
    # ties, including a write or a completed check exactly on the boundary.
    for marks in combinations_with_replacement(range(5), 4):
        for deadline in range(5):
            times = (deadline, *marks)
            if set(times) == set(range(max(times) + 1)):
                yield times


def check_trace(case, expected):
    # Translate each rank to every deadline on the planned 50 ms grid.
    # A single-sender trace exercises the caller's choice of time origin.
    d, *marks = case
    gates, waves = [], []
    for wave in range(1, WAVES + 1):
        gate, start, sent, finish = (wave * pace.clocks.INTERVAL_NS + mark - d for mark in marks)
        gates.append(gate)
        waves.append([(start, sent, finish)])
    trace = dict(released_ns=gates, waves=waves)
    counts = [0] * 6
    counts[expected] = 1
    require(paced.progress(trace, 1) == [counts] * WAVES, "wrong progress at deadline")


def decisions():
    cases = list(orders())
    source = "".join(" ".join(map(str, case)) + "\n" for case in cases)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Deadline.lean"],
                                     input=source, text=True, timeout=90)
    expected = list(map(int, output.splitlines()))
    require(expected == [paced.bucket(*case) for case in cases], "deadline classification")
    for case, answer in zip(cases, expected, strict=True):
        check_trace(case, answer)
    print(len(cases), "deadline orderings matched Lean")


def progress(groups):
    # The sixth counter counts a subset of queued requests. Each sender
    # has just one socket here, so none can be behind a sibling on its lane.
    points = (p for group in groups for p in group["progress"])
    gate, queued, writing, waiting, done, behind = map(sum, zip(*points, strict=True))
    require(behind == 0 and done + writing + waiting + queued + gate ==
            sum(g["checked"] for g in groups), "expected one sender per socket")
    return gate + queued, writing, waiting


def report(root):
    pins, rows = factors.read(root / "trials.jsonl")
    old, previous = factors.read(HERE.parent / "confirm.jsonl")
    require(pins == (old if root == HERE else board.capture.artifacts(root)), "different binaries")
    seen = {tuple(g["wave_ns"]) for r in previous for g in r["cycles"]}
    windows = validate(pins, rows, seen)
    decisions()
    for mode in MODES:
        for arm in ARMS:
            selected = [g for r in rows if r["mode"] == mode and r["arm"] == arm for g in r["cycles"]]
            print(mode, arm, "late before write / writing / awaiting check", *progress(selected))
    indexed = {(r["batch"], r["arm"], r["mode"]): r for r in rows}
    with patch.object(capacity, "ARMS", ARMS), patch.object(capacity, "placement", placement):
        capacity.report(indexed, windows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
