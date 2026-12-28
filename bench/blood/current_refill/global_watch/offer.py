"""Compare exactly the same batches with and without a quick watch offer."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess

from . import demand, quiet
from .demand import DRIVER, load, metrics, require

CALENDAR = "5e8d96d0905bde8f4bb67c15b94a7c7627dc59252b9e215b5c6f4c0d15cbf416"
BATCH = "3366db2affda45d7547f41518fbaaf8805ef978beed3ef3a0cec9229d5d78b93"
CANDIDATE = "assist"
PINS = {"Hyper": demand.PINS["Hyper"], "guard": quiet.PIN, "assist": "d0c2556c096a77ea13e47462beb1cd9b950f7ec4f99d7e9861e3d96da537f8f3"}
ORDER = [("Hyper", 0, "single"), ("assist", 1, "single")] + [
    (variant, k, shape) for k in (2, 4) for shape in ("single", "spread")
    for variant in ("assist", "guard")]


def plan(reverse):
    return [(n, *ORDER[demand.ORDER.index((k, w, shape))])
            for n, k, w, shape in demand.plan(reverse)]


def identity(n, variant, count, shape):
    row = demand.identity(n, count, 8, shape)
    return dict(row, variant=variant, server=PINS[variant])


def capture(file, steps, guard, assist, driver, hyper):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    apps = {"guard": guard, CANDIDATE: assist, "Hyper": hyper}

    def verify():
        require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER == DRIVER, "driver")
        for name, binary in apps.items():
            require(sha256(binary.read_bytes()).hexdigest() == PINS[name], "wrong build")

    verify()
    with file.open("x") as stream:
        for step in steps:
            n, name, count, shape = step
            row = identity(*step)
            try:
                row.update(demand.trial(apps[name], driver, hyper, count, 8, shape, fixed=True))
            except (OSError, AssertionError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                row.update(failure=repr(exc))
            print(json.dumps(row), file=stream, flush=True)
    verify()


def read(lines, steps):
    require(load.DRIVER == DRIVER and (load.OPEN, load.HOT, load.WAVES) == (1000, 100, 20), "driver")
    groups = defaultdict(dict)
    for line, step in zip(lines, steps, strict=True):
        n, name, count, shape = step
        row = json.loads(line)
        require(all(row[k] == v for k, v in identity(*step).items()), "arm")
        groups[name, count, shape][n] = demand.validate(row, n, count, shape)
    return groups


def compare(groups):
    winners = {2, 4}
    print("arm watches shape rate cpu_us cores dispatch_ms exchange_ms release_ms peak_KiB end_KiB wins_Hyper wins_guard")
    for arm in ORDER:
        variant, count, shape = arm
        runs = groups[arm]
        require(set(runs) == set(range(1, 6)), "missing round")
        values = list(map(median, zip(*runs.values())))
        wins = []
        controls = [ORDER[0]]
        if variant == CANDIDATE and count > 1:
            controls.append(("guard", count, shape))
        for control in controls:
            pairs = groups[control]
            better = sum(runs[n][0] > pairs[n][0] for n in runs)
            wins.append(better)
            if variant == CANDIDATE and (better < 3 or values[0] <= median(v[0] for v in pairs.values())):
                winners.discard(count)
        print(*arm, *(round(v, 3) for v in values), *wins)
    return winners


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=4, metavar=("GUARD", "ASSIST", "DRIVER", "HYPER"))
    variant = p.add_mutually_exclusive_group()
    variant.add_argument("--calendar", action="store_true", help="compare worker-local dates to the grouped control")
    variant.add_argument("--batch", action="store_true", help="use the grouped Blood store in place of assist")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--pair", type=Path)
    args = p.parse_args()
    if args.pair and (args.capture or args.reverse):
        p.error("pair expects two archived orders")
    if args.calendar:
        PINS["guard"] = BATCH
        print("guard = grouped control without the Date cache")
    if args.batch or args.calendar:
        CANDIDATE = "calendar" if args.calendar else "batch"
        del PINS["assist"]
        PINS[CANDIDATE] = CALENDAR if args.calendar else BATCH
        ORDER = [(CANDIDATE if v == "assist" else v, k, shape) for v, k, shape in ORDER]
    steps = plan(args.reverse)
    if args.capture:
        capture(args.file, steps, *(x.resolve() for x in args.capture))
    winners = compare(read(args.file.read_text().splitlines(), steps))
    if args.pair:
        winners &= compare(read(args.pair.read_text().splitlines(), plan(True)))
    print("both shapes against both controls", sorted(winners))
    raise SystemExit(int(not winners))
