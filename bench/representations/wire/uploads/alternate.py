"""Hold one warmed process per build and rotate short checked batches on one CPU."""
import argparse
from contextlib import ExitStack, contextmanager
import csv
import os
from pathlib import Path
import subprocess
import sys

from bench.library import process_clock
from bench.representations.lifetime.report import effect
from .inline import CASES, ORDERS


@contextmanager
def reader(dll, case, count, batches):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="1", DOTNET_TieredCompilation="0")
    cmd = ["dotnet", dll, case, str(count), str(batches)]
    with subprocess.Popen(cmd, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            clock = process_clock(proc.pid)
            if proc.stdout.readline().strip() != "ready":
                raise ValueError("warmup")

            def run(last):
                start = clock()
                print("start", file=proc.stdin, flush=True)
                signal = proc.stdout.readline()
                cpu = clock() - start
                if signal.strip() != "done" or cpu <= 0:
                    raise ValueError("incomplete interval")
                print("report", file=proc.stdin, flush=True)
                name, n, allocated, wall = proc.stdout.readline().strip().split(",")
                if name != case or int(n) != count or min(int(allocated), int(wall)) <= 0:
                    raise ValueError("batch output")
                if not last and proc.stdout.readline().strip() != "ready":
                    raise ValueError("next interval")
                return cpu, int(wall), int(allocated)

            yield run
            if proc.wait(timeout=10) != 0:
                raise ValueError("process exit")
        finally:
            if proc.poll() is None:
                proc.kill()


def count(case):
    return 1024 if case == "many128" else 4096


def collect(path, cases, orders):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("case,round,order,build,n,cpu_ns,wall_ns,allocated_bytes".split(","))
    for case in cases:
        with ExitStack() as stack:
            probes = {}
            for build in orders[0]:
                dll = path / ("before" if build == "copy" else build) / "Example.dll"
                probes[build] = stack.enter_context(reader(dll, case, count(case), len(orders)))
            for i, order in enumerate(orders):
                for j, build in enumerate(order):
                    writer.writerow([case, i, j, build, count(case), *probes[build](i + 1 == len(orders))])
                    sys.stdout.flush()


def report(path, cases, orders):
    expected = [(case, i, j, name) for case in cases for i, order in enumerate(orders)
                for j, name in enumerate(order)]
    results = {case: [{} for _ in orders] for case in cases}
    metrics = ("cpu_ns", "wall_ns", "allocated_bytes")
    with path.open() as source:
        for row, key in zip(csv.DictReader(source), expected, strict=True):
            case, i, _, build = key
            values = {k: int(row[k]) / count(case) for k in metrics}
            if ((row["case"], int(row["round"]), int(row["order"]), row["build"]) != key
                    or int(row["n"]) != count(case) or min(values.values()) <= 0):
                raise ValueError(key)
            results[case][i][build] = values
    for case in cases:
        for name in orders[0]:
            if name in ("before", "copy"):
                continue
            pairs = [dict(row, after=row[name]) for row in results[case]]
            for metric in metrics:
                a, b, change, gap, wins = effect(pairs, metric)
                print(case, name, metric, round(a, 2), round(b, 2),
                      f"{change:+.1f}% gap {gap:.1f}% lower {wins}/{len(orders)}")


def main(cases, orders):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    (report if args.report else collect)(args.path, cases, orders)


if __name__ == "__main__":
    main(CASES, ORDERS * 4)
