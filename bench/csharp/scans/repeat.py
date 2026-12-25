"""Compare eight groups of two alternating pairs from bench.allocations --scans."""
import csv
from pathlib import Path
from statistics import mean, median
import sys


def compare(rows):
    if len(rows) != 32:
        raise ValueError("Expected 16 before/after pairs")
    if len({(r["requests"], r["read_bytes"], r["write_bytes"], r["writes"]) for r in rows}) != 1:
        raise ValueError("Different exchange counts")
    before, after = [], []
    slower = beyond = 0
    for i in range(0, len(rows), 4):
        group = rows[i:i + 4]
        order = [(r["server"], int(r["trial"])) for r in group]
        first = i // 2 + 1
        if order != [("before", first), ("after", first), ("after", first + 1), ("before", first + 1)]:
            raise ValueError("Unexpected launch order")
        a, b, c, d = [int(r["cpu_ticks"]) / (10 * int(r["requests"])) for r in group]
        before.extend((a, d))
        after.extend((b, c))
        change = mean((b, c)) - mean((a, d))
        slower += change > 0
        beyond += change > max(abs(a - d), abs(b - c))
    return median(before), median(after), slower, beyond


def main(path):
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    workloads = dict.fromkeys(r["workload"] for r in rows)
    if len(workloads) != 9:
        raise ValueError("Expected nine scan workloads")
    hold = False
    print("workload,before_us,after_us,slower_groups,slower_beyond_both_gaps")
    for name in workloads:
        a, b, slower, beyond = compare([r for r in rows if r["workload"] == name])
        print(f"{name},{a:.3f},{b:.3f},{slower},{beyond}")
        hold |= slower >= 7 and beyond >= 6
    if hold:
        raise SystemExit("Investigate a repeated slowdown before adopting the change")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("repeat.csv"))
