"""Measure native Blood line-buffer pushes and capacity growth independently of timings.

Run from the repository root with env.sh sourced and an empty output directory.
  python -m bench.representations.field_cost.meter /tmp/field-meter --build .
  python tools/netns.py python -m bench.representations.field_cost.meter /tmp/field-meter
"""
import argparse
import csv
from pathlib import Path
import sys

from bench.representations.borrowing import meter

# The classifier can change work per field, independently of line ownership.
STORAGE = {"before": "before", "classified": "before", "helper": "helper", "both": "helper"}
CASES = ("small", "wide", "many", "one", "absent", "large", "fixed", "echo", "near", "long")


def measure(output):
    meter.fields()
    meter.run.PORT = 19701
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("build,case,close,n,pushes,copied_bytes,field_bytes,cap_increases,cap_bytes_added,signature".split(","))
    signatures = {}
    for trial, storage in STORAGE.items():
        for case in CASES:
            for row in meter.measure(output / trial / "meter", storage, case):
                assert signatures.setdefault(case, row[-1]) == row[-1]
                writer.writerow((trial, *row[1:]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build", type=Path, help="build only, using this source tree")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.build:
        for trial in STORAGE:
            meter.build(args.build.resolve(), args.output.resolve() / trial / "meter", trial)
    else:
        measure(args.output.resolve())
