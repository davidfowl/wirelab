"""Locate the first round with no remaining path to a timely final suffix."""
from collections import Counter
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from . import receipt_budget, test_close_paths as history, vacancy_gate
from .. import dispatch
from ..gates import require

PAUSE = 30 * dispatch.MS
END = dispatch.LIMIT
PRIOR = dict(history.PRIOR, count=vacancy_gate.OCCUPANCY)
CURRENT = dict(reply=vacancy_gate.REPLY)


def boundary(round_no):
    return END - (40 - round_no) * PAUSE


def first_lost(paths):
    require(len(paths) == 8, "client count")
    for path in paths:
        require(len(path) == 40 and all(type(t) is int for t in path), "milestones")
        require(all(a + PAUSE <= b for a, b in zip(path, path[1:])), "short interval")
    for index, times in enumerate(zip(*paths, strict=True), 1):
        if min(times) >= boundary(index):
            return index
    return None


def inspect(row):
    elapsed = round(row["waiter_ms"] * dispatch.MS)
    require(row["passed"] is (elapsed < END), "deadline")
    if "trace" not in row:
        return None, None
    trace = row["trace"]
    require(dispatch.path(trace)["elapsed"] == elapsed, "waiter clock")
    start = trace["waiter"]["start"]
    paths = [[before - start for before, _ in c["sleep"][:-1]] + [c["sends"][-1] - start]
             for c in trace["clients"]]
    lost = first_lost(paths)
    require(lost is None or not row["passed"], "timely waiter despite lost paths")
    return paths, lost


def phases(trace, lost):
    """Classify the cutoff round immediately before its threshold."""
    at = trace["waiter"]["start"] + boundary(lost)
    result = Counter()
    for c in trace["clients"]:
        if c["sends"][lost] >= at:
            result["before attempt"] += 1
        elif c["sent"][lost - 1] >= at:
            result["in send"] += 1
        elif c["verified"][lost - 1] >= at:
            result["before verified"] += 1
        else:
            result["after verified"] += 1
    return result


def receipts(row):
    """Return receipt and verification offsets for attempts before the cutoff."""
    receipt_budget.wake_budget.check(row, "4", "server")
    _, lost = inspect(row)
    require(lost is not None, "no cutoff")
    occupied, _ = receipt_budget.join(row)
    trace = row["trace"]
    at = trace["waiter"]["start"] + boundary(lost)
    result = []
    for i, (c, (_, intervals)) in enumerate(zip(trace["clients"], occupied, strict=True)):
        if c["sends"][lost] < at:
            _, _, shortest, longest = intervals[lost - 1]
            checked = c["verified"][lost - 1] - at
            result.append((i, checked - longest, checked - shortest, checked))
    return lost, result


def cross_check(samples):
    with TemporaryDirectory() as tmp:
        path = Path(tmp, "clients")
        with path.open("w") as stream:
            for paths, _ in samples:
                print(*(",".join(map(str, client)) for client in paths), file=stream)
        lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                         Path(__file__).with_name("Cutoff.lean"), path], text=True)
    require(list(map(int, lines.splitlines())) == [lost or 41 for _, lost in samples], "Lean replay")


def report(pins):
    counts, rounds, samples = Counter(), Counter(), []
    for row, traced in history.orders(pins):
        paths, lost = inspect(row)
        if traced:
            samples.append((paths, lost))
        if row["passed"]:
            counts["pass"] += 1
        elif not traced:
            counts["untraced"] += 1
        elif lost is None:
            counts["timely attempt"] += 1
        else:
            rounds[lost] += 1
            if pins == CURRENT:
                print(row["name"], round(row["waiter_ms"], 3), lost, boundary(lost) // dispatch.MS,
                      dict(phases(row["trace"], lost)))
    cross_check(samples)
    return counts, rounds


if __name__ == "__main__":
    for label, pins in (("prior", PRIOR), ("reply", CURRENT)):
        summary, missed = report(pins)
        print(label, dict(summary), dict(sorted(missed.items())))
