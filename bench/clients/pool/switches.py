"""Count how often a client's threads sleep per request, and compare builds.

usage: switches.py [--rounds N] [--csv FILE] NAME=COMMAND ...

A voluntary context switch is a thread that gave up its core to wait. The
kernel's totals include threads that have ended. There is no warmup, so
use this for clients without a JIT compiler."""
import argparse
import csv
import os
from pathlib import Path
import statistics
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from bench.clients.run import CORES, start

LEVELS = [(8, 8), (64, 8)]
COUNT = 40000
FIELDS = "round callers most build cpu_us sleeps preempted rate p99_us".split()


def trial(command, callers, most, port):
    client = start([*command.split(), port, str(most), str(callers), "0", str(COUNT)], CORES[:2])
    try:
        assert client.stdout.readline() == "ready\n", "no start"
        began = time.perf_counter()
        client.stdin.write("\n")
        client.stdin.flush()
        assert client.stdout.readline() == "done\n", "a request failed"
        seconds = time.perf_counter() - began
        client.stdin.write("\n")
        client.stdin.close()
        took = sorted(int(line) for line in client.stdout)
        _, status, usage = os.wait4(client.pid, 0)
        client.returncode = os.waitstatus_to_exitcode(status)
        assert client.returncode == 0 and len(took) == COUNT, "bad exit"
    finally:
        client.kill()
    return dict(cpu_us=round((usage.ru_utime + usage.ru_stime) / COUNT * 1e6, 2), sleeps=round(usage.ru_nvcsw / COUNT, 3),
                preempted=round(usage.ru_nivcsw / COUNT, 3), rate=round(COUNT / seconds), p99_us=round(took[COUNT * 99 // 100] / 1000, 1))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--csv")
    parser.add_argument("builds", nargs="+")
    options = parser.parse_args()
    builds, rows = dict(build.split("=", 1) for build in options.builds), []
    with start([str(HERE.parent / "origin/origin")], CORES[2:4]) as origin:
        try:
            port = origin.stdout.readline().strip()
            for number in range(options.rounds):
                for callers, most in LEVELS:
                    names = list(builds)
                    first = number % len(names)  # A different build goes first in each round.
                    for name in names[first:] + names[:first]:
                        rows.append(dict(round=number, callers=callers, most=most, build=name, **trial(builds[name], callers, most, port)))
        finally:
            origin.kill()
    if options.csv:
        with open(options.csv, "w", newline="") as file:
            writer = csv.DictWriter(file, FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print("| Callers, connections | Build | CPU per request, µs | Sleeps per request | Requests per second | p99, µs |\n|---|---|---:|---:|---:|---:|")
    for callers, most in LEVELS:
        for name in builds:
            mine = [row for row in rows if (row["callers"], row["build"]) == (callers, name)]
            middle = lambda key: statistics.median(row[key] for row in mine)
            costs = [row["cpu_us"] for row in mine]
            print(f"| {callers}, {most} | {name} | {middle('cpu_us'):.1f} ({min(costs):.1f} to {max(costs):.1f}) | {middle('sleeps'):.2f} | {middle('rate'):,.0f} | {middle('p99_us'):,.0f} |")


if __name__ == "__main__":
    main()
