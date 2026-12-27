"""Check raw samples before comparing CPU changes within each rotation."""
import csv
from pathlib import Path
from statistics import median
import sys

from .run import METHODS

VALUES = ("0", "3", "123", "4096", "65536", "16777216", "0003", "12", "123456", "7654321")
CASES = (*VALUES, "padded", "mix")


def samples(root):
    results = {(case, name): [] for case in CASES for name in METHODS}
    for order in ("forward", "reverse"):
        with (root / (order + ".csv")).open() as source:
            rows = list(csv.DictReader(source))
        if len(rows) != len(results) or {(r["case"], r["mode"]) for r in rows} != results.keys():
            raise ValueError("Incomplete rotation")
        for row in rows:
            case = row["case"]
            n = 8192 if case == "padded" else 1 << 20
            if case == "mix":
                total = sum(int(VALUES[i % len(VALUES)]) for i in range(16384)) * (n // 16384)
            else:
                total = n * (3 if case == "padded" else int(case))
            if (int(row["iterations"]), int(row["checksum"]), float(row["allocated_bytes"])) != (n, total, 0):
                raise ValueError(row)
            for i in range(len(METHODS)):
                cpu, elapsed = float(row[f"process_ns_{i}"]), float(row[f"elapsed_ns_{i}"])
                if not (0 < cpu < float("inf") and 0 < elapsed < float("inf")):
                    raise ValueError(row)
                results[case, row["mode"]].append(cpu)
    return results


def report(root):
    data = samples(root)
    print("case", *METHODS, "packed_vs_shipping_pct", "packed_wins")
    for case in CASES:
        base, packed = data[case, "ShippingByte"], data[case, "PackedByte"]
        deltas = [100 * (p / b - 1) for p, b in zip(packed, base, strict=True)]
        print(case, *(round(median(data[case, m]), 2) for m in METHODS),
              round(median(deltas), 1), sum(d < 0 for d in deltas))


if __name__ == "__main__":
    for root in sys.argv[1:] or [Path(__file__).resolve().parent]:
        report(Path(root))
