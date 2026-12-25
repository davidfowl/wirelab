"""Run the native component alone, alternating variants on the same core."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

from bench.blood.scans.run import workloads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=12)
    args = parser.parse_args()
    if args.pairs < 1 or args.pairs % 2:
        parser.error("use a positive even pair count")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["pair", "position", "build", "case", "requests", "wall_ns"])
    order = ("baseline", "candidate")
    for pair in range(args.pairs):
        for case, (target, cut) in workloads().items():
            if cut is not None:
                continue
            for position, name in enumerate(order if pair % 2 == 0 else order[::-1]):
                command = [args.output / "probe", name, target]
                count, elapsed = map(int, subprocess.check_output(command, timeout=20).split())
                if count != 16777216 // len(target) or elapsed <= 0:
                    raise ValueError("unexpected native timing result")
                writer.writerow([pair, position, name, case, count, elapsed])


if __name__ == "__main__":
    main()
