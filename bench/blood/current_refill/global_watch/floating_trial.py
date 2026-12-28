"""Compare fixed and floating workers on identical four-watch demand shapes."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess

from . import demand, offer
from .demand import DRIVER, load, require

PINS = {"Hyper": demand.PINS["Hyper"], "fixed": offer.BATCH,
        "floating": "657b139e14701768ffd98bcf6fcf643456cf183e3c4a22a00a9c624c019ba336"}
ORDER = [("Hyper", "single"), ("floating", "single"), ("fixed", "spread"),
         ("fixed", "single"), ("floating", "spread")]


def plan(reverse=False):
    steps = [(n + 1, *ORDER[(n + offset) % 5]) for n in range(5) for offset in (0, 1, -1, 2, -2)]
    return steps[::-1] if reverse else steps


def identity(n, variant, shape):
    count = 0 if variant == "Hyper" else 4
    donors = 1 if variant == "floating" else 2
    return dict(round=n, variant=variant, shape=shape, count=count, server=PINS[variant],
                workers=[donors] * count, helpers=4 if variant == "floating" else 0,
                slots=[256] * count, driver=DRIVER)


def capture(path, steps, fixed, floating, driver, hyper):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime")
    apps = {"Hyper": hyper, "fixed": fixed, "floating": floating}

    def verify():
        require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER == DRIVER, "client")
        for variant, binary in apps.items():
            require(sha256(binary.read_bytes()).hexdigest() == PINS[variant], variant)

    verify()
    with path.open("x") as stream:
        for n, variant, shape in steps:
            row = identity(n, variant, shape)
            try:
                row.update(demand.trial(apps[variant], driver, hyper, row["count"], 8, shape, fixed=True))
            except (OSError, AssertionError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                row.update(failure=repr(error))
            print(json.dumps(row), file=stream, flush=True)
    verify()


def read(lines, steps):
    require(load.DRIVER == DRIVER and (load.OPEN, load.HOT, load.WAVES) == (1000, 100, 20), "driver")
    groups = defaultdict(dict)
    failures = []
    for line, step in zip(lines, steps, strict=True):
        n, arm, shape = step
        row = json.loads(line)
        require(all(row[k] == v for k, v in identity(*step).items()), "configuration")
        if "failure" in row:
            failures.append((step, row["failure"]))
        else:
            groups[arm, shape][n] = demand.validate(row, n, row["count"], shape)
    if failures:
        for failure in failures:
            print("failed trial", *failure)
        raise SystemExit(1)
    return groups


def compare(groups):
    print("arm shape GET/s CPU_us cores dispatch99_ms exchange99_ms release99_ms peak_KiB end_KiB wins_Hyper wins_fixed")
    passed = True
    for arm in ORDER:
        runs = groups[arm]
        require(set(runs) == set(range(1, 6)), "rounds")
        values = list(map(median, zip(*runs.values())))
        wins = []
        for other in [ORDER[0], ("fixed", arm[1])] if arm[0] == "floating" else [ORDER[0]]:
            pairs = groups[other]
            wins.append(sum(runs[i][0] > pairs[i][0] for i in runs))
            if arm[0] == "floating" and (wins[-1] < 3 or values[0] <= median(x[0] for x in pairs.values())):
                passed = False
        print(*arm, *(round(x, 3) for x in values), *wins)
    return passed


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=4, metavar=("FIXED", "FLOATING", "DRIVER", "HYPER"))
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--pair", type=Path)
    args = p.parse_args()
    if args.pair and (args.capture or args.reverse):
        p.error("pair requires two archived orders")
    steps = plan(args.reverse)
    if args.capture:
        capture(args.file, steps, *(s.resolve() for s in args.capture))
    passed = compare(read(args.file.read_text().splitlines(), steps))
    if args.pair:
        passed &= compare(read(args.pair.read_text().splitlines(), plan(True)))
    raise SystemExit(int(not passed))
