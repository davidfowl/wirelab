"""Replay the C17 comparison. Require explicit opt-in for a partial server set."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

from bench.scale import run
from bench.scale.run import COPY, C_POOLS, NGINX

# The cases of the kept recordings. "browser" joined run.CASES later.
CASES = ("3 B", "64 KiB", "1 MiB", "100 open", "1000 open")
SERVERS = ("C17", "nginx", "nginx x4", "C#", "Blood", "Rattle")
METRICS = ("rps", "cpu_us_per_request", "p99_us", "end_kib")


def summarize(rows, trials, servers=SERVERS, cases=CASES):
    if trials < 1:
        raise ValueError("need at least one trial")
    expected = {(case, trial, server) for case in cases
                for trial in range(1, trials + 1) for server in servers}
    samples = {}
    for row in rows:
        key = case, trial, server = row["case"], int(row["trial"]), row["server"]
        if key not in expected:
            raise ValueError(f"duplicate or unexpected sample {key}")
        expected.remove(key)
        size, count, _, requests = run.CASES[case]
        if (int(row["body_bytes"]), int(row["connections"]), int(row["requests"])) != (size, count, requests):
            raise ValueError(f"wrong workload {key}")
        values = tuple(float(row[name]) for name in METRICS)
        if not all(math.isfinite(value) and value > 0 for value in values):
            raise ValueError(f"invalid measurement {key}")
        samples.setdefault((case, server), []).append(values)
    if expected:
        raise ValueError(f"missing {len(expected)} samples including {min(expected)}")
    return [(case, server, *map(median, zip(*samples[case, server])))
            for case in cases for server in servers]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--trials", type=int, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--without-rattle", action="store_true")
    group.add_argument("--worker-comparison", action="store_true",
                       help="require all three C pools and both nginx configurations")
    args = parser.parse_args()
    engines = SERVERS[:-1] if args.without_rattle else SERVERS
    if args.worker_comparison:
        engines = (*C_POOLS, *(name for name in NGINX if name != COPY))
    with args.csv.open(newline="") as source:
        rows = list(csv.DictReader(source))
    cases = run.CASES if any(row["case"] == "browser" for row in rows) else CASES
    results = summarize(rows, args.trials, engines, cases)
    if args.without_rattle:
        print("Partial comparison without native Rattle")
    print("case | server | GET/s | CPU µs/GET | p99 µs | end PSS KiB")
    for case, server, rate, cpu, latency, pss in results:
        print(f"{case} | {server} | {rate:.0f} | {cpu:.2f} | {latency:.1f} | {pss:.0f}")
