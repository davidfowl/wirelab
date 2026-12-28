"""Short, order-balanced active GET trials for Blood admission candidates."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
from unittest.mock import patch

from .. import queue_trial as queue
from ..share import PINS, metrics, report, require, run

ARMS = queue.ORDER
NORMAL = ((4, 100), (4, 1000))
SWEEP = ((1, 1000), (2, 1000), (4, 1000))


def plan(reverse=False, sweep=False):
    # A balanced six-treatment Latin square. The other three rows are
    # the reverses of these, so each arm follows every other arm once.
    cases = SWEEP if sweep else NORMAL
    points = []
    for i in range(3):
        for cpus, size in cases[i:] + cases[:i]:
            for offset in (0, 1, -1, 2, -2, 3):
                points.append((i + 1, cpus, size, ARMS[(i + offset) % 6]))
    return points[::-1] if reverse else points


@contextmanager
def machine(cpus):
    original = os.sched_getaffinity(0)
    try:
        mask = set(range(cpus))
        os.sched_setaffinity(0, mask)
        require(os.sched_getaffinity(0) == mask, "CPU placement")
        with patch.dict(os.environ, GOMAXPROCS=str(cpus), TOKIO_WORKER_THREADS=str(cpus)):
            yield
    finally:
        os.sched_setaffinity(0, original)


def identity(point, digest):
    number, cpus, size, arm = point
    pool = run.listener("Blood", size)["pool"] if arm in (*queue.COUNTS, "shipping") else None
    return dict(round=number, cpus=cpus, clients=size, arm=arm, pool=pool,
                driver=PINS["active"], sha256=digest if arm in queue.COUNTS else PINS[arm])


def capture(path, points, digest, folder, nginx, hyper, candidate):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "use CPUs 0-3 with assertions")
    bins = {"queue": candidate, "nginx x4": nginx, "Hyper": hyper,
            "active": folder/"active", "shipping": folder/"stores"/"shipping"}
    pins = dict(PINS, queue=digest)

    def verify():
        for arm, binary in bins.items():
            require(sha256(binary.read_bytes()).hexdigest() == pins[arm], "binary changed: " + arm)

    verify()
    with path.open("x") as stream:
        for point in points:
            _, cpus, size, arm = point
            with machine(cpus):
                try:
                    data = queue.trial(arm, size, bins)
                except (OSError, AssertionError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    # Keep the point. Do not retry it or replace it with an average.
                    data = dict(failure=repr(error))
            print(json.dumps(dict(**identity(point, digest), **data)), file=stream, flush=True)
    verify()


def read(lines, points, digest):
    groups = defaultdict(dict)
    failures, samples = [], []
    for line, point in zip(lines, points, strict=True):
        number, cpus, size, arm = point
        data = json.loads(line)
        expected = identity(point, digest)
        require({k: data[k] for k in expected} == expected, "different schedule, build or pool")
        if "failure" in data:
            failures.append((point, data["failure"]))
            continue
        engine = "Blood" if data["pool"] else arm
        row = dict(round=number, clients=size, server=engine, **run.listener(engine, size), **data["result"])
        report.check(row)
        if row["status"] != "ok":
            failures.append((point, row["status"]))
            continue
        counts = data["occupancy"]
        if engine == "Blood":
            k = queue.COUNTS.get(arm, 1)
            cap = row["pool"]["connections"] // k
            if not (counts == sorted(counts) and len(counts) <= k and sum(counts) == size
                    and all(type(x) is int and 0 < x <= cap for x in counts)):
                failures.append((point, "invalid occupancy", counts))
                continue
            samples.append((size, k, *counts))
        else:
            require(counts == [], "unexpected occupancy")
        groups[cpus, size, arm][number] = metrics(row)
    return groups, failures, samples


def compare(groups, cases):
    print("cpus clients arm GET/s us/GET cores dispatch99_ms exchange99_ms release99_ms "
          "sampled_peak_KiB end_KiB wins/3_vs_Hyper paired_rate_ratio")
    missed = False
    winners = {"two", "four"}
    for cpus, size in cases:
        hyper = groups[cpus, size, "Hyper"]
        med = {}
        for arm in ARMS:
            runs = groups[cpus, size, arm]
            require(set(runs) == set(hyper) == {1, 2, 3}, "incomplete comparison")
            med[arm] = list(map(median, zip(*runs.values())))
            ratios = [runs[i][0]/hyper[i][0] for i in runs]
            wins = sum(r > 1 for r in ratios)
            print(cpus, size, arm, *(round(x, 3) for x in med[arm]), wins, round(median(ratios), 4))
            if wins < 2 or med[arm][0] <= median(r[0] for r in hyper.values()):
                winners.discard(arm)
        for arm in ("two", "four"):
            for control in ("one", "shipping"):
                a, b = med[arm], med[control]
                if a[0] <= b[0] or a[1] > b[1] or a[4] >= b[4]:
                    print("miss", cpus, size, arm, control)
                    missed = True
    print("Hyper throughput wins across all tested points", sorted(winners))
    return missed, winners


def decision(groups, cases, reverse_groups=None):
    missed, winners = compare(groups, cases)
    if reverse_groups is not None:
        reverse_missed, other = compare(reverse_groups, cases)
        missed |= reverse_missed
        winners &= other
        print("Hyper throughput wins in both orders", sorted(winners))
    return int(missed or not winners)


def replay(path, points, digest):
    with path.open() as stream:
        groups, failures, samples = read(stream, points, digest)
    if failures:
        for failure in failures:
            print("failed trial", *failure)
        raise SystemExit(1)
    queue.bounds(samples)
    return groups


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--capture", type=Path, nargs=4, metavar=("OUT", "NGINX", "HYPER", "CANDIDATE"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reverse", action="store_true")
    mode.add_argument("--pair", metavar="REVERSE_FILE", type=Path)
    parser.add_argument("--cpu-sweep", action="store_true")
    args = parser.parse_args()
    require(re.fullmatch("[0-9a-f]{64}", args.sha256), "expected candidate SHA-256")
    if args.capture and args.pair:
        parser.error("--pair is for offline replay")
    points = plan(args.reverse, args.cpu_sweep)
    if args.capture:
        capture(args.file, points, args.sha256, *(p.resolve() for p in args.capture))
    groups = replay(args.file, points, args.sha256)
    other = replay(args.pair, points[::-1], args.sha256) if args.pair else None
    raise SystemExit(decision(groups, SWEEP if args.cpu_sweep else NORMAL, other))
