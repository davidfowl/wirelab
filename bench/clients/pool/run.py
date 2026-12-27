"""Compare HTTP/1.1 client pools on one origin. See README.md.

usage: run.py [--rounds N] [--scale X] [--delay MS] [--csv FILE] [CLIENT ...]

With --delay the origin waits before each reply, and 1,000 callers wait with a
connection each. That shows what a request costs while nothing happens."""
import argparse
import csv
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from bench.clients.run import CORES, cpu, start

NET = ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Pool.dll")]
CLIENTS = {
    "C#": [*NET, "wirelab"], "HttpClient": [*NET, "httpclient"], "Blood": [str(HERE / "blood/client")], "Blood async": [str(HERE / "blood/client")],
    "Rattle": [os.environ.get("RATTLE_POOL_BENCH", str(ROOT / "src/rattle/bazel-bin/client_pool_bench"))],
    "Rattle async": [os.environ.get("RATTLE_ASYNC_BENCH", str(ROOT / "src/rattle/bazel-bin/async_pool_bench"))],
    "Go net/http": [str(HERE / "go/client")], "hyper": [str(HERE / "hyper/target/release/hyper-pool")],
}
# Callers and the most connections they may share.
LEVELS = [(1, 1), (8, 8), (64, 64), (64, 8)]
WARM, COUNT = 20000, 60000
SLOW, SLOW_WARM, SLOW_COUNT = [(1000, 1000)], 5000, 20000
# .NET compiles hot code again while it runs. With 20,000 requests of warmup that
# work fell into the measured part and tripled the user CPU at eight callers (#271).
MANAGED, MANAGED_WARM = ("C#", "HttpClient"), 200000
EXTRA = {"Blood async": ["async"]}
FIELDS = "round callers most client requests seconds cpu_us rate p50_us p99_us p999_us worst_us opened origin_busy rss_kib threads load".split()


def opened(origin):
    origin.stdin.write("\n")
    origin.stdin.flush()
    return int(origin.stdout.readline())


def trial(name, callers, most, warm, count, origin, port, settle):
    earlier = opened(origin)
    with start([*CLIENTS[name], port, str(most), str(callers), str(warm), str(count), *EXTRA.get(name, [])], CORES[:2]) as client:
        try:
            assert client.stdout.readline() == "ready\n", "the warmup failed"
            before, there, began = cpu(client.pid), cpu(origin.pid), time.perf_counter()
            client.stdin.write("\n")
            client.stdin.flush()
            time.sleep(settle)
            threads = len(os.listdir(f"/proc/{client.pid}/task"))
            assert client.stdout.readline() == "done\n", "a request failed"
            seconds = time.perf_counter() - began
            used, busy = cpu(client.pid) - before, cpu(origin.pid) - there
            status = Path(f"/proc/{client.pid}/status").read_text()
            peak = int(status.split("VmHWM:")[1].split()[0])
            client.stdin.write("\n")
            client.stdin.close()
            took = sorted(int(line) for line in client.stdout)
            assert client.wait(10) == 0, "bad exit"
        finally:
            client.kill()
    assert len(took) == count, f"{len(took)} replies for {count} requests"
    late = lambda part: round(took[min(count - 1, int(count * part))] / 1000, 1)
    return dict(requests=count, seconds=round(seconds, 4), cpu_us=round(used / count * 1e6, 2), rate=round(count / seconds),
                p50_us=late(0.5), p99_us=late(0.99), p999_us=late(0.999), worst_us=late(1), opened=opened(origin) - earlier,
                origin_busy=round(busy / seconds, 3), rss_kib=peak, threads=threads, load=round(os.getloadavg()[0], 2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--scale", type=float, default=1)
    parser.add_argument("--delay", type=int, default=0)
    parser.add_argument("--csv")
    parser.add_argument("clients", nargs="*")
    options = parser.parse_args()
    if len(CORES) < 4:
        raise SystemExit("needs two cores for the client and two for the origin")
    names = options.clients or list(CLIENTS)
    levels, warm, count = (SLOW, SLOW_WARM, SLOW_COUNT) if options.delay else (LEVELS, WARM, COUNT)
    warm, count = int(warm * options.scale), int(count * options.scale)
    rows, order = [], random.Random(289)
    with start([str(HERE.parent / "origin/origin"), str(options.delay)], CORES[2:4]) as origin:
        try:
            port = origin.stdout.readline().strip()
            for number in range(options.rounds):
                plan = [(level, name) for level in levels for name in names]
                order.shuffle(plan)
                for (callers, most), name in plan:
                    first = int(MANAGED_WARM * options.scale) if name in MANAGED else warm
                    result = trial(name, callers, most, first, count, origin, port, 0.5 if options.delay else 0)
                    rows.append(dict(round=number, callers=callers, most=most, client=name, **result))
        finally:
            origin.kill()
    if options.csv:
        with open(options.csv, "w", newline="") as file:
            writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    report(rows, names, levels)


def report(rows, names, levels):
    for callers, most in levels:
        print(f"\n| {callers} callers, {most} connections | CPU per request, µs | Requests per second | p50, µs | p99, µs | p99.9, µs | Opened, most | Peak MiB | Threads | Origin cores used |")
        print("|---" + "|---:" * 9 + "|")
        for name in names:
            mine = [row for row in rows if (row["callers"], row["most"], row["client"]) == (callers, most, name)]
            middle = lambda key: statistics.median(row[key] for row in mine)
            def spread(key):
                values = [row[key] for row in mine]
                return f"{middle(key):,.0f} ({min(values):,.0f} to {max(values):,.0f})"
            print(f"| {name} | {spread('cpu_us')} | {spread('rate')} | {middle('p50_us'):,.0f} | {spread('p99_us')} | {middle('p999_us'):,.0f} | "
                  f"{max(row['opened'] for row in mine)} | {middle('rss_kib') / 1024:.1f} | {middle('threads'):.0f} | {middle('origin_busy'):.2f} |")


if __name__ == "__main__":
    main()
