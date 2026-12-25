"""Check workload identity, then compare matched upload intervals."""
import argparse
import csv
from pathlib import Path
from statistics import median

from measure import BUILDS, GROUPS, OFFSETS, TRIALS, WIDTHS, schedule


def read_counts(path):
    with path.open() as file:
        rows = list(csv.DictReader(file))
    pulls = {}
    expected = [(name, width) for name in ("signal", "clock") for width in WIDTHS]
    for row, (name, width) in zip(rows, expected, strict=True):
        if (row["build"], int(row["width"]), int(row["requests"])) != (name, width, 16):
            raise ValueError(row)
        # 8 KiB transport reads. The head displaces the last few bytes
        # into one more read, whatever slice size the application chooses.
        data = 65536 // width + 1 if width else 0
        elapsed = 2 * data + 2 if width else 1
        counts = [data, int(bool(width)), 9, int(name == "clock"), elapsed if name == "clock" else 0]
        keys = ("data_pulls", "end_pulls", "transport_reads", "starts", "elapsed")
        if [int(row[key]) for key in keys] != [16 * n for n in counts]:
            raise ValueError(row)
        pulls[width] = int(row["data_pulls"]) // 16
    return pulls
