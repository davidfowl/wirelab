"""Compare two C17 builds with the same nginx, workload and worker counts."""
import argparse
import csv
from pathlib import Path
import random
import subprocess
import sys
import tempfile

from bench.scale import run
from bench.scale.c17 import summarize
from comparison.boundary.run import nginx_command

CASES = ("3 B", "1000 open", "64 KiB", "1 MiB")
NAMES = ("before", "after", "before x1", "after x1", "nginx")


def workload(case, long_warmup):
    size, count, warmup, requests = run.CASES[case]
    if long_warmup:
        warmup = 20_000 if case == "1 MiB" else 500_000
    return size, count, warmup, requests


def samples(builds, nginx, load, trials, long_warmup):
    run.PORTS.update(dict.fromkeys(run.C_POOLS, 18128))
    for trial in range(1, trials + 1):
        for case in CASES:
            size, count, warmup, requests = workload(case, long_warmup)
            names = list(NAMES)
            random.Random(f"{trial} {case}").shuffle(names)
            for name in names:
                with tempfile.TemporaryDirectory() as folder:
                    work = Path(folder)
                    if name == "nginx":
                        engine = name
                        base = nginx_command(nginx, work, run.PORTS[engine])
                    else:
                        label, _, pool = name.partition(" ")
                        engine = "C17 x1" if pool else "C17"
                        base = [str(builds[label]), "--scale", str(run.PORTS[engine])]
                    cmd = run.command(engine, base, work, count)
                    yield dict(case=case, trial=trial, server=name, body_bytes=size, connections=count,
                               **run.measure(engine, cmd, load, size, count, warmup, requests))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--long-warmup", action="store_true",
                        help="warm for 500,000 GETs, or 20,000 at 1 MiB")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", nargs=3, type=Path, metavar=("BEFORE", "AFTER", "NGINX"))
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("need at least one trial")
    if args.replay:
        if args.long_warmup:
            parser.error("warmup applies to capture only")
        with args.replay.open(newline="") as stream:
            rows = summarize(csv.DictReader(stream), args.trials, NAMES, CASES)
        print("case | server | GET/s | CPU µs/GET | p99 µs | end PSS KiB")
        for case, name, rate, cpu, latency, pss in rows:
            print(f"{case} | {name} | {rate:.0f} | {cpu:.2f} | {latency:.1f} | {pss:.0f}")
        return
    before, after, nginx = (p.resolve(strict=True) for p in args.run)
    with tempfile.TemporaryDirectory() as folder:
        load = str(Path(folder) / "load")
        subprocess.run(["go", "build", "-o", load, "bench/scale/main.go"], check=True)
        writer = None
        for row in samples(dict(before=before, after=after), nginx, load, args.trials, args.long_warmup):
            if writer is None:
                writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            sys.stdout.flush()


if __name__ == "__main__":
    main()
