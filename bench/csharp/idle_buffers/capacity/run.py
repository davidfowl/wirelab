"""Paired prompt response costs with disjoint CPU sets and no forced GC."""
import argparse
from contextlib import contextmanager
import csv
from itertools import permutations
import os
from pathlib import Path
import random
import subprocess
import sys

from bench.library import memory, process_clock
from ..run import answer

CANDIDATES = ("grow", "wait", "adaptive")


def builds(candidate):
    if candidate not in CANDIDATES:
        raise ValueError("unknown candidate")
    return ("stock", "repeat", candidate)


SIZES = (3, 1024)
PEERS, SENDERS = 1000, 4
WARM, MEASURE = 12000, 20000


@contextmanager
def child(cpus, *args):
    command = ["taskset", "-c", ",".join(map(str, cpus)), *args]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            yield proc
            if proc.wait(timeout=15):
                raise RuntimeError(f"{args[0]} failed to exit cleanly")
        finally:
            if proc.poll() is None:
                proc.kill()


def send(proc, value):
    proc.stdin.write(f"{value}\n")
    proc.stdin.flush()


def sample(server, requests):
    send(server, requests)
    allocated, gen0, gen2 = map(int, answer(server).split())
    return allocated, gen0, gen2


def measure(work, kind, size, cpus):
    tree = work / ("stock" if kind == "repeat" else kind)
    with child(cpus[2:], "dotnet", tree / "publish/Probe.dll", str(size)) as server:
        port = str(int(answer(server)))
        cpu = process_clock(server.pid)
        with child(cpus[:2], work / "load", port, "/", str(size),
                   *map(str, (PEERS, SENDERS, WARM, MEASURE))) as client:
            if answer(client).strip() != "ready":
                raise ValueError("missing warmup")
            start, young, full = sample(server, WARM)
            before = cpu()
            send(client, "go")
            result = answer(client)
            used = cpu() - before
            n, wall, p50, p99, dials = result.strip().split(",")
            if int(n) != MEASURE or int(dials) != 0:
                raise ValueError(f"request count or reconnects: {result}")
            end, gen0, gen2 = sample(server, WARM + MEASURE)
            pss = memory(server.pid, "smaps_rollup", "Pss")
            rss = memory(server.pid, "smaps_rollup", "Rss")
            send(client, "done")
        # The extra sweep runs after recording both CPU and memory.
        sample(server, WARM + MEASURE + PEERS)
        server.stdin.close()
    return dict(requests=n, new_connections=dials, final_sweep=PEERS, cpu_ns=used, wall_ns=wall,
                p50_us=p50, p99_us=p99, allocated=end-start, gen0=gen0-young,
                gen2=gen2-full, pss_kib=pss, rss_kib=rss)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--candidate", choices=CANDIDATES, default="grow")
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) < 4:
        raise ValueError("need four CPUs")
    print(f"client {cpus[:2]}, server {cpus[2:]}", file=sys.stderr)
    rng = random.Random(296)
    orders = list(permutations(builds(args.candidate)))
    rng.shuffle(orders)
    writer = None
    for number, order in enumerate(orders[:1] if args.smoke else orders, 1):
        for size in rng.sample(SIZES, len(SIZES)):
            for position, kind in enumerate(order, 1):
                print(number, size, kind, file=sys.stderr)
                row = dict(round=number, position=position, size=size, kind=kind,
                           **measure(args.work, kind, size, cpus))
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()


if __name__ == "__main__":
    main()
