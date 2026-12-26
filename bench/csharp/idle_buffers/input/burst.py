"""Release a dedicated sender for each quiet connection at one barrier."""
import argparse
import csv
from itertools import permutations
import os
from pathlib import Path
import random
import subprocess
import sys

from bench.library import memory, process_clock
from ..build import ROOT
from ..capacity.run import PEERS, builds, child, sample, send
from ..run import answer

CLOCKS = ("lag99", "lag_max", "exchange99", "exchange_max", "finish99", "finish_max")


def build(work):
    scale = (ROOT / "bench/scale/main.go").read_text()
    prefix, main, _ = scale.partition("func main() {")
    if not main:
        raise ValueError("review scale client entry point")
    source = work / "burst.go"
    source.write_text(prefix + Path(__file__).with_name("burst.go.in").read_text())
    subprocess.run(["go", "build", "-o", work / "burst", source], check=True)


def measure(work, kind, cpus):
    app = work / ("stock" if kind == "repeat" else kind) / "publish/Probe.dll"
    with child(cpus[2:], "dotnet", app, "3") as server:
        port = str(int(answer(server)))
        cpu = process_clock(server.pid)
        with child(cpus[:2], work / "burst", port, str(PEERS)) as client:
            if answer(client).strip() != "ready":
                raise ValueError("warmup missing")
            start, young, full = sample(server, PEERS)
            before = memory(server.pid, "smaps_rollup", "Pss")
            peak = memory(server.pid, "status", "VmHWM")
            begin = cpu()
            send(client, "go")
            line = answer(client)
            cost = cpu() - begin
            count, *times = map(int, line.split())
            if count != PEERS:
                raise ValueError("incomplete burst")
            end, gen0, gen2 = sample(server, 2 * PEERS)
            after = memory(server.pid, "smaps_rollup", "Pss")
            high = memory(server.pid, "status", "VmHWM")
            send(client, "done")
        sample(server, 3 * PEERS)
        server.stdin.close()
    return dict(requests=count, final_sweep=PEERS, cpu_ns=cost, allocated=end-start,
                gen0=gen0-young, gen2=gen2-full, before_pss=before, after_pss=after,
                before_hwm=peak, after_hwm=high, **dict(zip(CLOCKS, times, strict=True)))


def schedule(candidate, reverse=False):
    orders = list(permutations(builds(candidate)))
    random.Random(296).shuffle(orders)
    if reverse:
        return [order[::-1] for order in reversed(orders)]
    return orders


def run(work, candidate="wait", reverse=False):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("need four CPUs and assertions")
    build(work)
    orders = schedule(candidate, reverse)
    writer = None
    for number, order in enumerate(orders, 1):
        for position, kind in enumerate(order, 1):
            print(number, kind, file=sys.stderr)
            row = dict(round=number, position=position, kind=kind, **measure(work, kind, cpus))
            if writer is None:
                writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--candidate", choices=("wait", "adaptive"), default="wait")
    parser.add_argument("--reverse", action="store_true", help="reverse the entire launch sequence")
    args = parser.parse_args()
    run(args.work.resolve(), args.candidate, args.reverse)
