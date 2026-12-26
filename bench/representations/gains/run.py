"""Time the same consumers on one warm listener per build and pair."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
import os
from pathlib import Path
from statistics import median
import sys

from bench.representations.storage.mixed import mixed
from bench.representations.storage.run import run
from bench.representations.storage.report import CASES
from bench.representations.classification.run import drive_get, fields, pinned


def measure(proc, case, drive, rounds):
    clock = run.process_clock(proc.pid)
    warm = run.memory(proc.pid, "smaps_rollup", "Rss")
    start = clock()
    times, signature = drive(case, rounds)
    elapsed = clock() - start
    return summarize(proc, warm, elapsed, times, rounds, signature)


def summarize(proc, warm, elapsed, times, rounds, signature):
    rss = run.memory(proc.pid, "smaps_rollup", "Rss")
    private = run.memory(proc.pid, "smaps_rollup", "Private_Dirty")
    assert proc.poll() is None and elapsed > 0
    times.sort()
    n = len(times)
    assert n == rounds * run.PER_CONNECTION
    return (n, round(elapsed / n, 1), warm, rss, private,
            round(median(times) / 1000, 2), round(times[(99*n-1)//100] / 1000, 2), signature)


def writer():
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow("pair,engine,case,build,n,cpu_ns,warm_kib,rss_kib,private_dirty_kib,p50_us,p99_us,signature".split(","))
    return out


def listener(server, build, engine, port):
    cmd = ["dotnet", build / "csharp/Example.dll"] if engine == "csharp" else [build / engine]
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    return server([*cmd, str(port)], port, env=env)


def compare(root, engine, rounds, server_cpu, cases):
    fields()
    run.PORT = 19659
    signatures = {}
    server = run.server if server_cpu is None else partial(pinned, run.server, server_cpu)
    out = writer()
    with ThreadPoolExecutor(max_workers=2) as pool:
        drives = {name: (name, run.drive) for name in CASES}
        drives["mixed"] = ("mixed", partial(mixed, clients=pool, drive=run.drive, names=list(CASES)))
        drives["pipeline"] = ("small", partial(drive_get, split=False))
        drives["split"] = ("long", partial(drive_get, split=True))
        for pair in range(6):
            order = cases[pair % len(cases):] + cases[:pair % len(cases)]
            for version in ("before", "after")[::1 if pair % 2 == 0 else -1]:
                with listener(server, root / version, engine, run.PORT) as proc:
                    for name in order:
                        case, drive = drives[name]
                        _, signature = drive(case, 16)
                        assert signatures.setdefault(case, signature) == signature
                    for name in order:
                        case, drive = drives[name]
                        row = measure(proc, case, drive, rounds)
                        assert signatures[case] == row[-1]
                        out.writerow([pair, engine, name, version, *row])
                        sys.stdout.flush()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("engine", choices=["csharp", "blood", "rust", "native"])
    cli.add_argument("--rounds", type=int, default=64)
    cli.add_argument("--server-cpu", type=int)
    names = [*CASES, "mixed", "pipeline", "split"]
    cli.add_argument("--cases", nargs="+", choices=names, default=names)
    args = cli.parse_args()
    if not __debug__ or args.rounds < 8 or args.rounds % 8 or len(set(args.cases)) != len(args.cases):
        cli.error("use assertions, distinct cases and positive rounds in multiples of eight")
    compare(args.root, args.engine, args.rounds, args.server_cpu, args.cases)
