"""Measure an independent connection while another peer withholds response reads."""
import argparse
from contextlib import nullcontext
from collections import defaultdict
import csv
import json
from math import ceil
import os
from pathlib import Path
import socket
from statistics import median
import sys
import tempfile
import time

from bench.library import memory, PER_CONNECTION, PORTS, process_clock, programs
from conformance.run import CASES, HOST, TIMEOUT, paused, quick, resources
from tests.interop import server


def queued(slow):
    """Inspect only the server half of this loopback TCP connection."""
    if slow is None:
        return 0
    local = f"0100007F:{slow.getpeername()[1]:04X}"
    remote = f"0100007F:{slow.getsockname()[1]:04X}"
    for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
        row = line.split()
        if row[1:3] == [local, remote] and row[3] == "01":
            return int(row[4].split(":")[0], 16)
    raise RuntimeError("expected an established slow connection")


def drive(address, small, connections):
    times = []
    for _ in range(connections):
        start = time.perf_counter_ns()
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            for i in range(PER_CONNECTION):
                quick(peer, reader, small, close=i == PER_CONNECTION-1)
                end = time.perf_counter_ns()
                times.append(end - start)
                start = end
    return times


def measure(cmd, port, case, held, connections):
    address = (HOST, port)
    with server(cmd, port) as proc:
        cpu = process_clock(proc.pid)
        large, small = resources(case, address)
        drive(address, small, 4)
        warm = memory(proc.pid, "smaps_rollup", "Rss")
        with (paused(address, large, small, case["pairs"], drain=True) if held else nullcontext()) as slow:
            # Give the transport a chance to fill the window in either configuration.
            time.sleep(.1)
            before_queue = queued(slow)
            start_cpu = cpu()
            start = time.perf_counter_ns()
            times = drive(address, small, connections)
            duration = time.perf_counter_ns() - start
            cpu_ns = cpu() - start_cpu
            after_queue = queued(slow)
            end = memory(proc.pid, "smaps_rollup", "Rss")
            if held and min(before_queue, after_queue) <= 0:
                raise RuntimeError("empty sender queue during pressure trial")
        # A full drain must leave a working service.
        drive(address, small, 1)
        if proc.poll() is not None or cpu_ns <= 0:
            raise RuntimeError("server exited or missing CPU time")
    times.sort()
    n = len(times)
    return dict(requests=n, wall_ns=duration, cpu_ns=cpu_ns, cpu_us=round(cpu_ns/n/1000, 3),
                p50_us=times[ceil(n*.5)-1]/1000, p99_us=times[ceil(n*.99)-1]/1000,
                warm_kib=warm, end_kib=end, queue_before=before_queue, queue_after=after_queue)


def trials(args):
    case = next(c for c in json.loads(CASES.read_text())["cases"] if c["id"] == "pressure.progress")
    native = Path(programs(None)["Rattle"][0])
    if native.read_bytes() != native.with_suffix(".verdict").read_bytes():
        raise ValueError("native store differs from verdict")
    order = ["Kestrel", "Go", "Node", "nginx"] if args.nginx else []
    order.extend([*programs(None), "C# inline"])
    for trial in range(1, args.trials+1):
        for name in order:
            for held in ([False, True] if trial % 2 else [True, False]):
                with tempfile.TemporaryDirectory() as scratch:
                    engine = "C#" if name == "C# inline" else name
                    cmd = programs(Path(scratch), args.go_origin, args.nginx)[engine]
                    if name == "C# inline":
                        cmd = ["env", "DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1", *cmd]
                    port = PORTS[engine]
                    counters = measure(cmd, port, case, held, args.connections)
                    yield dict(server=name, trial=trial, held=int(held), **counters)
        order.append(order.pop(0))


def report(rows):
    groups = defaultdict(dict)
    workloads = set()
    for row in rows:
        name, trial, held = row["server"], int(row["trial"]), int(row["held"])
        n = int(row["requests"])
        q = [int(row["queue_before"]), int(row["queue_after"])]
        if (trial < 1 or held not in (0, 1) or (trial, held) in groups[name]
                or (min(q) <= 0 if held else q != [0, 0])
                or n <= 0 or n % PER_CONNECTION or int(row["cpu_ns"]) <= 0
                or min(int(row[k]) for k in ("wall_ns", "warm_kib", "end_kib")) <= 0
                or float(row["cpu_us"]) != round(int(row["cpu_ns"])/n/1000, 3)
                or not 0 < float(row["p50_us"]) <= float(row["p99_us"])):
            raise ValueError(f"inconsistent pressure trial for {name} {trial} held={held}")
        groups[name][trial, held] = row
        workloads.add(n)
    if len(workloads) != 1:
        raise ValueError("expected one workload")
    count = max(t for group in groups.values() for t, _ in group)
    expected = {(t, h) for t in range(1, count+1) for h in (0, 1)}
    if any(set(group) != expected for group in groups.values()):
        raise ValueError("incomplete pressure pairs")
    print(f"{count} pairs per server, {workloads.pop()} probes per process")
    print("| Server | CPU µs/req | Probe p99 µs | RSS MiB | Minimum queued B |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for name, group in groups.items():
        def pair(field, scale=1):
            return " → ".join(f"{median(float(group[t,h][field]) for t in range(1,count+1))/scale:,.2f}"
                              for h in (0, 1))
        least = min(int(group[t,1][key]) for t in range(1,count+1) for key in ("queue_before", "queue_after"))
        print(f"| {name} | {pair('cpu_us')} | {pair('p99_us')} | {pair('end_kib', 1024)} | {least:,} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, help="validate and summarize a results CSV")
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--connections", type=int, default=8)
    args = parser.parse_args()
    if args.report:
        with args.report.open() as file:
            report(csv.DictReader(file))
        sys.exit(0)
    if bool(args.nginx) != bool(args.go_origin) or min(args.trials, args.connections) < 1:
        parser.error("supply both comparison servers or neither, and positive counts")
    if "DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS" in os.environ:
        parser.error("unset DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS")
    writer = None
    for row in trials(args):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
