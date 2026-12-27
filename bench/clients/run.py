"""Compare HTTP/1.1 clients on one origin. See README.md.

usage: run.py [--rounds N] [--scale X] [--csv FILE] [CLIENT ...]"""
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
NET = ["dotnet", str(HERE / "csharp/bin/Release/net11.0/Clients.dll")]
CLIENTS = {
    "C#": [*NET, "wirelab"], "HttpClient": [*NET, "httpclient"], "Blood": [str(HERE / "blood/client")],
    "Rattle": [os.environ.get("RATTLE_BENCH", str(HERE.parents[1] / "src/rattle/bazel-bin/client_bench"))],
    "Go net/http": [str(HERE / "go/client")], "hyper": [str(HERE / "hyper/target/release/hyper-client")],
}
CASES = {"small": 40000, "large": 10000, "trailer": 40000, "post": 40000}
WARM = 20000
# .NET compiles hot code again while it runs, and 20,000 requests are too few to finish that (#271).
MANAGED, MANAGED_WARM = ("C#", "HttpClient"), 200000
TICK = os.sysconf("SC_CLK_TCK")
CORES = sorted(os.sched_getaffinity(0))
FIELDS = "round case client requests seconds cpu_us rate origin_busy rss_kib load".split()


def cpu(pid):
    """Seconds of user and kernel time, including threads that have ended."""
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / TICK


def start(command, cores):
    return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            preexec_fn=lambda: os.sched_setaffinity(0, cores))


def trial(command, case, count, warm, origin, port):
    with start([*command, port, case, str(warm), str(count)], CORES[:2]) as client:
        try:
            assert client.stdout.readline() == "ready\n", "the warmup failed"
            before, there, began = cpu(client.pid), cpu(origin.pid), time.perf_counter()
            client.stdin.write("\n")
            client.stdin.flush()
            assert client.stdout.readline() == "done\n", "a request failed"
            seconds = time.perf_counter() - began
            used, busy = cpu(client.pid) - before, cpu(origin.pid) - there
            status = Path(f"/proc/{client.pid}/status").read_text()
            peak = int(status.split("VmHWM:")[1].split()[0])
            client.stdin.write("\n")
            client.stdin.close()
            assert client.wait(10) == 0, "bad exit"
        finally:
            client.kill()
    return dict(requests=count, seconds=round(seconds, 4), cpu_us=round(used / count * 1e6, 2), rate=round(count / seconds),
                origin_busy=round(busy / seconds, 3), rss_kib=peak, load=round(os.getloadavg()[0], 2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--scale", type=float, default=1)
    parser.add_argument("--csv")
    parser.add_argument("clients", nargs="*")
    options = parser.parse_args()
    if len(CORES) < 4:
        raise SystemExit("needs two cores for the client and two for the origin")
    names = options.clients or list(CLIENTS)
    rows, order = [], random.Random(265)
    with start([str(HERE / "origin/origin")], CORES[2:4]) as origin:
        try:
            port = origin.stdout.readline().strip()
            for number in range(options.rounds):
                plan = [(case, name) for case in CASES for name in names]
                order.shuffle(plan)
                for case, name in plan:
                    first = int((MANAGED_WARM if name in MANAGED else WARM) * options.scale)
                    result = trial(CLIENTS[name], case, int(CASES[case] * options.scale), first, origin, port)
                    rows.append(dict(round=number, case=case, client=name, **result))
        finally:
            origin.kill()
    if options.csv:
        with open(options.csv, "w", newline="") as file:
            writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    for case in CASES:
        print(f"\n| {case} | CPU per request, µs | lowest to highest | Requests per second | Peak memory, MiB | Origin cores used |\n| --- | --- | --- | --- | --- | --- |")
        for name in names:
            mine = [row for row in rows if row["case"] == case and row["client"] == name]
            middle = lambda key: statistics.median(row[key] for row in mine)
            costs = [row["cpu_us"] for row in mine]
            print(f"| {name} | {middle('cpu_us'):.1f} | {min(costs):.1f} to {max(costs):.1f} | {middle('rate'):,.0f} | {middle('rss_kib') / 1024:.1f} | {middle('origin_busy'):.2f} |")


if __name__ == "__main__":
    main()
