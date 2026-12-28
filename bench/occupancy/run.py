"""Linux loopback store experiment with two paced request streams and stalled output."""
import argparse
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
import csv
import json
from math import ceil
from pathlib import Path
import socket
import sys
import time

from bench.library import memory, process_clock
from bench.occupancy.retention import Retention
from bench.pressure import drive, queued
from bench.recovery import sockets
from comparison.boundary.run import HERE, PORTS, programs
from conformance.run import CASES, HOST, TIMEOUT, paused, quick, resources
from tests.interop import server

# Both lanes use the same request and expect the same marker. Only the
# connection lifetime differs. The two release sequences are staggered.
LIFETIMES = (64, 4)
HELD = 6
RECOVERY_SECONDS = 2
NS = 1_000_000_000


def lane(address, small, index, count, rate, ready):
    samples = []
    lifetime = LIFETIMES[index]
    start = ready.result()
    for base in range(0, count, lifetime):
        with ExitStack() as owner:
            for i in range(lifetime):
                due = start + ((base+i)*2 + index)*NS // rate
                delay = due - time.monotonic_ns()
                if delay > 0:
                    time.sleep(delay/NS)
                sent = time.monotonic_ns()
                if i == 0:
                    peer = owner.enter_context(socket.create_connection(address, TIMEOUT))
                    reader = owner.enter_context(peer.makefile("rb"))
                quick(peer, reader, small, close=i == lifetime-1)
                end = time.monotonic_ns()
                samples.append((sent-due, end-sent, end-due))
    return samples


def completed(pid, baseline):
    deadline = time.monotonic() + RECOVERY_SECONDS
    while sockets(pid) != baseline:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"socket count did not return to {baseline}")
        time.sleep(.005)


def refill(address, pid, baseline, small, observation=None):
    # Keep every replacement open until all eight complete. Otherwise a
    # single surviving worker could answer all eight probes serially.
    with ExitStack() as owners:
        peers = []
        for _ in range(HELD + len(LIFETIMES)):
            peer = owners.enter_context(socket.create_connection(address, TIMEOUT))
            reader = owners.enter_context(peer.makefile("rb"))
            quick(peer, reader, small)
            peers.append((peer, reader))
            if observation:
                observation.mark(f"first({len(peers)})")
        full = sockets(pid)
        if full != baseline + len(peers):
            raise RuntimeError(f"expected eight additional sockets, got {full-baseline}")
        if observation:
            observation.mark(f"full({full - baseline})")
        for index, pair in enumerate(peers, 1):
            quick(*pair, small, close=True)
            if observation:
                observation.mark(f"second({index})")
    completed(pid, baseline)
    return full


def p99(samples):
    return sorted(samples)[ceil(.99 * len(samples))-1]


def run_pair(pid, address, large, small, pairs, held, count, rate, baseline, retain=False):
    observation = Retention(pid, baseline) if retain else None
    cpu = process_clock(pid)
    with ThreadPoolExecutor(max_workers=2) as pool, ExitStack() as readers:
        slow = [readers.enter_context(paused(address, large, small, pairs, drain=False))
                for _ in range(held)]
        time.sleep(.1)
        queues = [queued(s) for s in slow]
        before = sockets(pid)
        if before != baseline+held:
            raise RuntimeError(f"unexpected socket count {before} before measurement")
        if observation:
            observation.opened(slow)
        ready = Future()
        tasks = [pool.submit(lane, address, small, i, count, rate, ready) for i in range(2)]
        try:
            start_cpu = cpu()
            start = time.monotonic_ns()
            ready.set_result(start)
        finally:
            if not ready.done():
                ready.cancel()
        batches = [t.result() for t in tasks]
        elapsed = time.monotonic_ns()-start
        cost = cpu()-start_cpu
        queues.extend(queued(s) for s in slow)
        if held and min(queues) <= 0:
            raise RuntimeError("no queued bytes on at least one paused connection")
        rss = memory(pid, "smaps_rollup", "Rss")
        if observation:
            observation.blocked(slow)
            observation.mark("release")
        release = time.monotonic_ns()
    completed(pid, baseline)
    idle = time.monotonic_ns()
    full = refill(address, pid, baseline, small, observation)
    recovered = time.monotonic_ns()
    common = dict(held=held, rate=rate, requests=2*count, wall_ns=elapsed, cpu_ns=cost,
                  queue_min=min(queues, default=0), idle_sockets=baseline, held_sockets=before,
                  refill_sockets=full, final_sockets=sockets(pid), rss_kib=rss,
                  end_kib=memory(pid, "smaps_rollup", "Rss"), idle_ns=idle-release,
                  refill_ns=recovered-release)
    if observation:
        common.update(observation.recovered())
    for lifetime, batch in zip(LIFETIMES, batches, strict=True):
        lag, duration, total = zip(*batch)
        common.update({f"lag_{lifetime}_ns": p99(lag), f"service_{lifetime}_ns": p99(duration),
                       f"due_{lifetime}_ns": p99(total)})
    return common


def run(args):
    commands = programs(None)
    binary = Path(commands["Rattle"][0])
    if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
        raise RuntimeError("Rattle executable differs from its native verdict")
    if args.kestrel:
        commands["Kestrel"] = ["dotnet", str(HERE/"kestrel/bin/Release/net11.0/Origin.dll"),
                               str(PORTS["Kestrel"])]
    case, = (c for c in json.loads(CASES.read_text())["cases"] if c["id"] == "pressure.progress")
    for name, cmd in commands.items():
        address = (HOST, PORTS[name])
        if args.server_cpus:
            cmd = ["taskset", "-c", args.server_cpus, *cmd]
        with server(cmd, address[1]) as proc:
            large, small = resources(case, address)
            drive(address, small, 4)
            time.sleep(.1)
            baseline = sockets(proc.pid)
            refill(address, proc.pid, baseline, small)
            for trial in range(1, args.trials+1):
                for held in ((0, HELD) if trial % 2 else (HELD, 0)):
                    row = run_pair(proc.pid, address, large, small, case["pairs"], held,
                                   args.per_lane, args.rate, baseline, args.retention)
                    yield dict(server=name, trial=trial, **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--rate", type=int, default=1024, help="combined scheduled GETs per second")
    parser.add_argument("--per-lane", type=int, default=1024, help="GETs per lane per arm")
    parser.add_argument("--kestrel", action="store_true")
    parser.add_argument("--retention", action="store_true", help="sample process PSS and track paused socket identities")
    parser.add_argument("--server-cpus", help="Linux taskset list for the server process only")
    args = parser.parse_args()
    if not __debug__ or min(args.rate, args.per_lane, args.trials) <= 0 or args.trials % 2 or args.per_lane % 64:
        parser.error("use assertions, a positive rate, even trials and a positive multiple of 64 GETs per lane")
    writer = None
    for row in run(args):
        if not writer:
            writer = csv.DictWriter(sys.stdout, list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()


if __name__ == "__main__":
    main()
