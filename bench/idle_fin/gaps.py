"""Measure six persistent HTTP/1.1 connections across the short receive timeout."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import socket
import time

from bench.idle_fin.run import GET, LAST, PEERS, quiet, switches
from bench.library import memory, process_clock
from tests.interop import server
from tests.library.consumers import HELLO, response
from tests.library.outcomes import free_port

GAPS_MS = (0, 40, 90, 100, 110, 160, 300)
BUILDS = ("original", "poll", "short")
ORDERS = tuple(permutations(BUILDS))
WARMUP = 3


def schedule(block, cycles):
    # Change both the starting gap and direction. Use the same order for
    # all builds in a block, without sorting all short or long gaps together.
    pattern = (0, 160, 90, 110, 40, 300, 100)
    for i in range(cycles):
        start = (block + i) % len(pattern)
        gaps = pattern[start:] + pattern[:start]
        yield from (reversed(gaps) if (block + i) % 2 else gaps)


def exchange(peers, previous, gap):
    late, latency, finished = [], [], []
    for (peer, reader), end in zip(peers, previous, strict=True):
        due = end + gap * 1_000_000
        remaining = due - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / 1e9)
        start = time.monotonic_ns()
        peer.sendall(GET)
        response(reader, 200, HELLO)
        done = time.monotonic_ns()
        late.append(start - due)
        latency.append(done - start)
        finished.append(done)
    return finished, late, latency


def measure(address, pid, row):
    cpu = process_clock(pid)
    with ExitStack() as stack:
        peers = []
        for _ in range(PEERS):
            peer = stack.enter_context(socket.create_connection(address, 5))
            peers.append((peer, stack.enter_context(peer.makefile("rb"))))
        finished = [time.monotonic_ns()] * PEERS
        for _ in range(WARMUP):
            finished, _, _ = exchange(peers, finished, 0)
        quiet(peers)

        # No unmeasured settling pause. All six sockets and their workers
        # stay alive until after the last counter snapshot.
        changes = switches(pid)
        charged = cpu()
        started = time.monotonic_ns()
        for gap in schedule(row["block"], row["cycles"]):
            finished, late, latency = exchange(peers, finished, gap)
            now = cpu()
            count = switches(pid)
            if count < changes or now < charged:
                raise RuntimeError("server counters decreased")
            row["rounds"].append(dict(gap_ms=gap, late_ns=late, latency_ns=latency,
                                      cpu_ns=now - charged, switches=count - changes))
            changes, charged = count, now
        row["wall_ns"] = time.monotonic_ns() - started
        row["rss_kib"] = memory(pid, "smaps_rollup", "Rss")
        for peer, reader in peers:
            peer.sendall(LAST)
            response(reader, 200, HELLO)
            assert reader.read(1) == b""


def trial(path, row):
    data = path.read_bytes()
    row["sha256"] = sha256(data).hexdigest()
    if data != path.with_suffix(".verdict").read_bytes():
        raise ValueError("hello differs from its verdict")
    port = free_port()
    cmd = ["taskset", "-c", str(row["server_cpu"]), str(path.resolve()), str(port)]
    with server(cmd, port) as process:
        if os.sched_getaffinity(process.pid) != {row["server_cpu"]}:
            raise RuntimeError("wrong server affinity")
        measure(("127.0.0.1", port), process.pid, row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in BUILDS:
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--cycles", type=int, default=4)
    args = parser.parse_args()
    cpus = os.sched_getaffinity(0)
    if len(cpus) != 1 or not __debug__:
        parser.error("pin the client to one CPU and enable assertions")
    if args.cycles < 1 or args.cycles * len(GAPS_MS) + WARMUP + 1 > 100:
        parser.error("keep warmup, measured requests and close within the 100 request limit")
    failed = False
    for block, order in enumerate(ORDERS):
        for name in order:
            row = dict(block=block, build=name, cycles=args.cycles, client_cpu=next(iter(cpus)),
                       server_cpu=args.server_cpu, rounds=[])
            try:
                trial(getattr(args, name), row)
            except (AssertionError, OSError, RuntimeError, ValueError) as exc:
                row["error"] = repr(exc)
                failed = True
            print(json.dumps(row, separators=(",", ":")), flush=True)
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
