"""Run one CI lane, retaining only completed numeric samples on a failure."""
import argparse
import csv
import math
from pathlib import Path

from .run import SERVERS, soak

BASE_FIELDS = ("server", "period", "served", "refused", "cut", "reset", "errors",
               "p50_ms", "p99_ms", "slowest_ms", "empty_kib", "quiet_kib", "peak_kib",
               "ceiling_kib", "free", "sockets", "threads")
FIELDS = BASE_FIELDS + ("active_ns", "server_cpu_ns", "client_cpu_ns", "before_settle_kib",
                        "steady_count", "steady_min", "steady_max")
PERIODS = 20


def run(server, path):
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, lineterminator="\n")
        writer.writeheader()
        stream.flush()
        count = 0

        def record(row):
            nonlocal count
            if (row["server"] != server or row["period"] != count or
                    any(type(row[k]) not in (int, float) or not math.isfinite(row[k])
                        for k in FIELDS[1:])):
                raise ValueError("unexpected soak sample")
            writer.writerow(row)
            stream.flush()
            count += 1

        rows, missed = soak(server, PERIODS, 30, record, resources=True)
    if count != PERIODS or len(rows) != PERIODS:
        raise ValueError("incomplete soak")
    print(f"{server} completed {count} periods with {len(missed)} missed limits")
    return int(bool(missed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=SERVERS)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.server, args.csv))
