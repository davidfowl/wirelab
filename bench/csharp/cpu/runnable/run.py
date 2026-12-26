"""Measure both processes at rest between windows, outside the timed Go loop."""
from argparse import ArgumentParser
from itertools import permutations
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns

from bench.library import memory, process_clock
from ...idle_buffers.capacity.run import PEERS, WARM, MEASURE, answer, child, sample, send
from ...threadpool.latency.run import setting
from .build import WINDOWS
from .clocks import attribute, snapshot

SENDERS = {mode: dict(senders=count) for mode, count in (("one", 1), ("four", 4), ("repeat", 4))}
CLIENT = {mode: dict(senders=4, gomaxprocs=count) for mode, count in (("p1", 1), ("p2", 2), ("repeat", 2))}
SIZE = 3


def order(plan):
    for number, group in enumerate(permutations(plan), 1):
        for position, label in enumerate(group, 1):
            yield number, position, label


def throttles():
    # Shared cgroup events. Never assign these to either process.
    stats = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    return int(stats["nr_throttled"])


def window(server, client, clocks, number, start):
    pids = server.pid, client.pid
    start_scan = monotonic_ns()
    before = [snapshot(pid) for pid in pids]
    scanned = monotonic_ns() - start_scan
    quota = throttles()
    cpu = [clock() for clock in clocks]
    send(client, "go")
    reply = answer(client)
    used = [clock() - t for clock, t in zip(clocks, cpu, strict=True)]
    events = throttles() - quota
    start_scan = monotonic_ns()
    after = [snapshot(pid) for pid in pids]
    scanned += monotonic_ns() - start_scan
    requests, wall, p50, p99, dials = reply.strip().split(",")
    if int(requests) != MEASURE or int(dials):
        raise ValueError("incomplete window or socket replacement")
    end = sample(server, WARM + MEASURE * number)
    allocated, gen0, gen2 = (b - a for a, b in zip(start, end, strict=True))
    row = dict(window=number, requests=int(requests), reconnects=int(dials), wall_ns=int(wall),
               p50_us=float(p50), p99_us=float(p99), scan_ns=scanned, throttles=events,
               allocated=allocated, gen0=gen0, gen2=gen2)
    for i, name in enumerate(("server", "client")):
        row[name] = dict(cpu_ns=used[i], pss_kib=memory(pids[i], "smaps_rollup", "Pss"),
                         rss_kib=memory(pids[i], "smaps_rollup", "Rss"),
                         **attribute(pids[i], before[i], after[i], used[i]))
    return row, end


def launch(work, cpus, senders, gomaxprocs=None):
    prefix = ["env", f"GOMAXPROCS={gomaxprocs}"] if gomaxprocs else []
    rows = []
    with child(cpus[2:], "dotnet", work / "stock/publish/Probe.dll", str(SIZE)) as server:
        port = str(int(answer(server)))
        with child(cpus[:2], *prefix, work / "windows", port, "/", str(SIZE),
                   *map(str, (PEERS, senders, WARM, MEASURE))) as client:
            if answer(client).strip() != "ready":
                raise ValueError("warmup")
            start = sample(server, WARM)
            clocks = process_clock(server.pid), process_clock(client.pid)
            for number in range(1, WINDOWS + 1):
                row, start = window(server, client, clocks, number, start)
                rows.append(row)
            send(client, "done")
        sample(server, WARM + WINDOWS * MEASURE + PEERS)
        server.stdin.close()
    return rows


def run(work, plan):
    if "GOMAXPROCS" in os.environ:
        raise ValueError("unset inherited GOMAXPROCS")
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("requires four CPUs and assertions")
    print("client", cpus[:2], "server", cpus[2:], file=sys.stderr)
    with setting("default"):
        for number, position, label in order(plan):
            print(number, position, label, file=sys.stderr, flush=True)
            rows = launch(work, cpus, **plan[label])
            print(json.dumps(dict(round=number, position=position, label=label, **plan[label],
                                  size=SIZE, peers=PEERS, warm=WARM, sweep=PEERS, rows=rows),
                             separators=(",", ":"), allow_nan=False), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--client", action="store_true", help="vary Go parallelism with four senders")
    args = parser.parse_args()
    run(args.work.resolve(), CLIENT if args.client else SENDERS)
