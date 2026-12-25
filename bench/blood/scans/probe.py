"""Run the native component alone, alternating variants on the same core."""
import argparse
import csv
from pathlib import Path
import resource
import subprocess
import sys

from bench.blood.scans.run import workloads


def process_cpu_ns():
    # Includes process startup. Only one child runs between these readings.
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1e9)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=12)
    args = parser.parse_args()
    if args.pairs < 1 or args.pairs % 2:
        parser.error("use a positive even pair count")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["pair", "position", "build", "case", "requests", "wall_ns", "process_ns"])
    order = ("baseline", "candidate")
    for pair in range(args.pairs):
        for case, (target, cut) in workloads().items():
            if cut is not None:
                continue
            for position, name in enumerate(order if pair % 2 == 0 else order[::-1]):
                command = [args.output / "probe", name, target]
                start = process_cpu_ns()
                output = subprocess.check_output(command, timeout=20)
                cpu = process_cpu_ns() - start
                count, elapsed = map(int, output.split())
                if count != 16777216 // len(target) or elapsed <= 0 or cpu <= 0:
                    raise ValueError("unexpected native timing result")
                writer.writerow([pair, position, name, case, count, elapsed, cpu])


if __name__ == "__main__":
    main()
