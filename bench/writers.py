"""Alternate old and new store binaries on generated and stored response bodies."""
import argparse
import csv
from pathlib import Path
import sys

from bench.library import PER_CONNECTION, PORTS, measure, programs


def compare(baseline, trials, warmup, rounds):
    current = programs(None)
    previous = {
        "C#": ["dotnet", str(baseline / "Store.dll")],
        "Blood": [str(baseline / "blood")],
        "Rattle": [str(baseline / "rattle")],
    }
    for name in previous:
        previous[name].append(str(PORTS[name]))
    for commands in (previous, current):
        binary = Path(commands["Rattle"][0])
        if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
            raise ValueError(f"Native Rattle verdict mismatch for {binary}")

    order = list(current)
    builds = [("before", previous), ("after", current)]
    for trial in range(1, trials + 1):
        for size in (None, 65536):
            for engine in order:
                for label, commands in builds:
                    metrics = measure(engine, commands[engine], warmup, rounds, body_size=size)
                    yield dict(server=engine, trial=trial, build=label, body_bytes=size or 3,
                               warmup=warmup * PER_CONNECTION, **metrics)
        builds.reverse()
        order.append(order.pop(0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="previous store executables, dependencies and verdict")
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--warmup", type=int, default=16)
    parser.add_argument("--rounds", type=int, default=32)
    args = parser.parse_args()
    if not __debug__ or min(args.trials, args.rounds, args.warmup) < 1:
        parser.error("use positive counts and run without -O")
    writer = None
    for row in compare(args.baseline.resolve(), args.trials, args.warmup, args.rounds):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
