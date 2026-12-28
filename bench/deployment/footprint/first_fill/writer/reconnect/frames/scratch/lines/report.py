"""Recount contiguous and segmented line schedules and compare matched costs."""
import csv
from pathlib import Path
import sys

WIDTHS = [3, 32, 255, 256, 257, 1024, 8190, 8192]


def schedule():
    for order in ("forward", "reverse"):
        for arm in (("stock", "scratch") if order == "forward" else ("scratch", "stock")):
            for cut in (0, 1, 256):
                for width in (WIDTHS if order == "forward" else reversed(WIDTHS)):
                    yield order, arm, cut, width


def report(path):
    values = {}
    with path.open() as file:
        reader = csv.reader(file)
        if next(reader) != "order,arm,cut,width,requests,reads,allocated_bytes,cpu_ticks".split(","):
            raise ValueError("header")
        for (order, arm, cut, width), row in zip(schedule(), reader, strict=True):
            # One head read, then the field, CRLF and final CRLF in 8192-byte windows.
            pieces = {0: 2 + (width + 4 > 8192), 1: 3 + (width + 3 > 8192),
                      256: 3 + (width >= 256)}[cut]
            if row[:2] != [order, arm] or list(map(int, row[2:-2])) != [cut, width, 8192, pieces * 8192]:
                raise ValueError(row)
            allocated, ticks = map(int, row[-2:])
            if min(allocated, ticks) <= 0:
                raise ValueError(row)
            values[cut, width, order, arm] = allocated, ticks

    print("cut width order stock B/GET stock ns/GET scratch minus stock B/GET and CPU %")
    for cut, width, order, arm in values:
        if arm == "stock":
            a, cpu = values[cut, width, order, arm]
            b, other = values[cut, width, order, "scratch"]
            print(cut, width, order, a / 8192, round(cpu * 100 / 8192, 1),
                  (b - a) / 8192, round(100 * (other / cpu - 1), 1))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("trials.csv"))
