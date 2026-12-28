"""Compare the previous-owner rule with #375, outside timed launches."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from bench.rattle.ready_probe import marks
from bench.scale.rattle_active_skew import load
from bench.scale.rattle_claim_expiry import pins
from bench.scale.rattle_watches.trial import require
from .trial import plan, prior

CASES = (("single", "probe"), ("spread", "local"), ("single", "local"), ("spread", "probe"))


def capture(path, folder, driver):
    prior.setup(driver)
    bins = {arm: folder/arm for arm in ("probe", "local")}
    pins.verify(bins)
    with path.open("x") as stream:
        for shape, arm in CASES + CASES[::-1]:
            row = dict(server=pins.PINS[arm], driver=load.DRIVER, shape=shape, arm=arm)
            try:
                row.update(marks.measure(bins[arm], driver, shape, True))
            except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
    pins.verify(bins)
    prior.setup(driver)


def count(events, local):
    totals = Counter()
    last, incoming, outgoing = {}, {}, {}
    for event in events:
        mark, home, worker, target, path, result = event.split()
        home, worker, target = map(int, (home, worker, target))
        require(mark == "poll" and path in marks.PATHS and result in marks.RESULTS, "mark")
        require(home > 0 and target > 0 and worker in (0, 1), "identity")
        require((home != target) == (path == "neighbor"), "target")
        if path == "neighbor":
            require(incoming.setdefault(target, home) == home, "two sources")
            require(outgoing.setdefault(home, target) == target, "two targets")
        require(worker == 1 or path == "wait", "dedicated worker")
        # A trace may begin with an earned attempt from warmup. A
        # home-only wait can consume it without making the attempt.
        previous = last.get((home, worker))
        if previous and path != "wait":
            old_path, old_result = previous
            earned = old_result == "guest" and (not local or old_path != "neighbor")
            require((path == "probe") == earned, "wrong opportunity")
        if path == "probe":
            old_path = previous[0] if previous else "boundary"
            totals["after_"+old_path, result] += 1
        last[home, worker] = path, result
        totals[path, result] += 1
    require(len({home for home, _ in last} | set(incoming)) <= 4, "room limit")
    require(totals.total() and not sum(totals[p, "error"] for p in marks.PATHS), "wait error")
    return totals


def completed_calls(group):
    """Actual branch costs represented by returned epoll waits in this window."""
    return sum((2 if path in ("home", "neighbor") else 1) * group[path, result]
               for path in marks.PATHS for result in marks.RESULTS)


def read(lines):
    groups = {}
    for line, case in zip(lines, CASES + CASES[::-1], strict=True):
        row = json.loads(line)
        require("failure" not in row, row.get("failure", "trial"))
        shape, arm = case
        require((row["server"], row["driver"], row["shape"], row["arm"]) ==
                (pins.PINS[arm], load.DRIVER, shape, arm), "order or binary")
        require(row["checked"] == load.HOT * load.WAVES and row["reused"] == load.OPEN, "replies")
        require(row["end_map"] == sha256(row["owners"].encode()).hexdigest(), "changed owners")
        require(row["selected"] == load.select_indices(row["owners"], 4, shape), "assignment")
        totals = count(row["events"], arm == "local")
        require(totals["probe", "guest"] + totals["probe", "empty"] > 0, "unused probe")
        groups.setdefault(case, Counter()).update(totals)
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path)
    args = parser.parse_args()
    with plan():
        if args.capture:
            capture(args.path, *(p.resolve() for p in args.capture))
        with args.path.open() as stream:
            groups = read(stream)
    print("shape build path", *marks.RESULTS)
    for case, group in groups.items():
        print(*case, "represented wait calls", completed_calls(group))
        for path in (*marks.PATHS, "after_boundary", "after_wait", "after_home", "after_neighbor", "after_probe"):
            print(*case, path, *(group[path, result] for result in marks.RESULTS))
