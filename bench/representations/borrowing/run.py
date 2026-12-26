"""Rotate two baseline processes and two borrowing trials through each workload."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
from pathlib import Path
import sys

from bench.representations.classification.run import drive_get, fields, pinned, run
from bench.representations.storage.mixed import mixed

BUILDS = ["before", "direct", "helper", "copy"]
# Each occupies each position once. Each pair of neighbors occurs in both orders.
ORDERS = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]]
MIX = ["wide", "small", "one", "absent", "fixed", "echo", "large", "many"]
CASES = {
    "serial": ["small", "wide", "many", "large", "fixed", "echo", "mixed"],
    "pipeline": ["small", "many", "long"],
    "split": ["near", "long"],
    "repeat": ["wide", "many", "large", "mixed"],
    "controls": ["small", "fixed", "echo"],
}


def compare(root, mode, rounds, cycles, *, builds=BUILDS):
    fields()
    run.PORT = 19703
    run.CASES["mixed"] = b""
    cases = CASES[mode]
    drive = run.drive
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("round,order,case,build,n,cpu_ns,warm_kib,rss_kib,private_dirty_kib,p50_us,p99_us,signature".split(","))
    signatures = {}
    with ThreadPoolExecutor(max_workers=2) as clients:
        for cycle in range(cycles):
            start = cycle % len(cases)
            for case in cases[start:] + cases[:start]:
                if mode in ("pipeline", "split"):
                    run.drive = partial(drive_get, split=mode == "split")
                elif case == "mixed":
                    run.drive = partial(mixed, clients=clients, drive=drive, names=MIX)
                else:
                    run.drive = drive
                for order, index in enumerate(ORDERS[cycle % 4]):
                    build = builds[index]
                    directory = "before" if build == "copy" else build
                    row = run.measure(root / directory, "blood", case, rounds)
                    assert signatures.setdefault(case, row[-1]) == row[-1]
                    writer.writerow((cycle, order, case, build, *row))
                    sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=CASES)
    parser.add_argument("--rounds", type=int, default=64)
    parser.add_argument("--cycles", type=int, default=8)
    parser.add_argument("--server-cpu", type=int)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1 or args.rounds % 8 or args.cycles < 1 or args.cycles % 4:
        parser.error("enable assertions, use multiples of eight connections and four cycles")
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    compare(args.root, args.mode, args.rounds, args.cycles)
