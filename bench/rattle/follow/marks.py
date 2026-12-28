"""Check helper decisions on a trace window outside timing."""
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
from bench.rattle.two_neighbors.trial import ring
from .trial import plan, prior

PATHS = (*marks.PATHS, "follow")

CASES = (("single", "follow"), ("spread", "local"), ("single", "local"), ("spread", "follow"))


def capture(path, folder, driver):
    prior.setup(driver)
    bins = {arm: folder/arm for arm in ("follow", "local")}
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


def count(events, enabled):
    totals = Counter()
    last, edges = {}, set()
    for event in events:
        mark, home, worker, target, path, result = event.split()
        home, worker, target = map(int, (home, worker, target))
        require(mark == "poll" and path in PATHS and result in marks.RESULTS, "mark")
        require(home > 0 and target > 0 and worker in (0, 1), "identity")
        foreign = path in ("neighbor", "follow")
        require((home != target) == foreign, "target")
        require(enabled or path != "follow", "unexpected follow")
        if foreign:
            edges.add((home, target, 2))
        require(worker == 1 or path == "wait", "dedicated worker")
        # A trace may begin with an earned attempt from warmup. A
        # home-only wait can discard a pending local probe.
        previous = last.get((home, worker))
        if previous and worker == 1:
            old_path, old_result = previous
            earned = old_result == "guest" and old_path not in ("neighbor", "follow")
            owed = enabled and old_path == "neighbor" and old_result == "guest"
            require((path == "follow") == owed, "wrong follow")
            if path != "wait":
                require((path == "probe") == earned, "wrong opportunity")
        if path == "probe":
            old_path = previous[0] if previous else "boundary"
            totals["after_"+old_path, result] += 1
        last[home, worker] = path, result
        totals[path, result] += 1
    require(len({home for home, _ in last} | {target for _, target, _ in edges}) <= 4, "room limit")
    ring(edges)
    require(totals.total() and not sum(totals[p, "error"] for p in PATHS), "wait error")
    return totals


def completed_calls(group):
    return sum((2 if path in ("home", "neighbor") else 1) * group[path, outcome]
               for path in PATHS for outcome in marks.RESULTS)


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
        totals = count(row["events"], arm == "follow")
        require(totals["probe", "guest"] + totals["probe", "empty"] > 0, "unused probe")
        if arm == "follow":
            require(totals["follow", "guest"] + totals["follow", "empty"] > 0, "unused follow")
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
        print(*case, "represented waits", completed_calls(group))
        for path in PATHS:
            print(*case, path, *(group[path, result] for result in marks.RESULTS))
