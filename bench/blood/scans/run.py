"""Compare one ordinary GET stream per native Blood host, on two Linux CPUs."""
import argparse
import csv
from math import ceil
import os
from pathlib import Path
import socket
import sys
from time import perf_counter_ns

from bench.library import PER_CONNECTION, memory
from conformance.run import HOST, TIMEOUT, equal
from tests.interop import server
from tests.library.consumers import request
from tests.library.early_hints import check_date


def workloads():
    plain = (b"photo-2026.ABc_~/" * 256)[:4095]
    return {
        "short": (b"/photo", None),
        "long": (b"/" + plain, None),
        "split": (b"/" + plain, 2048),
        "early": (b"/%41" + plain[3:], None),
        "late": (b"/" + plain[:-3] + b"%41", None),
        "dense": (b"/" + b"%41" * 1365, None),
    }


def exchange(address, target, cut, rounds):
    def parts(close):
        message = request(b"GET", target, b"Connection: close\r\n" if close else b"")
        if cut is None:
            return (message,)
        index = len(b"GET ") + cut
        return message[:index], message[index:]

    frames = parts(False), parts(True)
    elapsed = []
    for _ in range(rounds):
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for i in range(PER_CONNECTION):
                close = i == PER_CONNECTION - 1
                start = perf_counter_ns()
                for part in frames[close]:
                    peer.sendall(part)
                # All these literal paths miss the example's root route.
                equal(reader.readline(), b"HTTP/1.1 404 \r\n", "status")
                check_date(reader)
                if close:
                    equal(reader.readline(), b"Connection: close\r\n", "close")
                tail = b"Content-Length: 9\r\n\r\nNot found"
                equal(reader.read(len(tail)), tail, "response")
                elapsed.append(perf_counter_ns() - start)
            equal(reader.read(1), b"", "EOF")
    return elapsed


def thread_cpu(pid):
    # Linux reports scheduled CPU nanoseconds per thread, including kernel time.
    return {task.name: int((task / "schedstat").read_text().split()[0])
            for task in Path(f"/proc/{pid}/task").iterdir()}


def measure(pid, address, target, cut, rounds):
    exchange(address, target, cut, 2)
    before = thread_cpu(pid)
    started = perf_counter_ns()
    samples = exchange(address, target, cut, rounds)
    wall = perf_counter_ns() - started
    after = thread_cpu(pid)
    equal(after.keys(), before.keys(), "server thread set")
    cpu = sum(after.values()) - sum(before.values())
    if cpu <= 0:
        raise RuntimeError("Linux task CPU accounting unavailable")
    p99 = sorted(samples)[ceil(0.99 * len(samples)) - 1]
    return len(samples), cpu, wall, p99, memory(pid, "smaps_rollup", "Rss")


def schedule(pairs, abba):
    cases = list(workloads())
    if abba and pairs % (2 * len(cases)):
        raise ValueError("ABBA needs one four-host group per case rotation")
    for pair in range(pairs):
        # In ABBA each rotation sees both host orders. The original run
        # advanced the rotation after every pair, tying it to host order.
        start = (pair // 2 if abba else pair) % len(cases)
        order = cases[start:] + cases[:start]
        variants = ("baseline", "candidate")
        for position, name in enumerate(variants if pair % 2 == 0 else variants[::-1]):
            yield pair, position, name, order


def run(args):
    os.sched_setaffinity(0, {args.client_cpu})
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["pair", "position", "build", "case", "requests", "cpu_ns",
                     "wall_ns", "p99_ns", "rss_kib"])
    cases = workloads()
    for pair, position, name, order in schedule(args.pairs, args.abba):
        with socket.socket() as reserve:
            reserve.bind((HOST, 0))
            address = reserve.getsockname()
        command = ["taskset", "-c", str(args.server_cpu), str(args.output / name), str(address[1])]
        with server(command, address[1]) as proc:
            for case in order:
                row = measure(proc.pid, address, *cases[case], args.rounds)
                writer.writerow([pair, position, name, case, *row])
                sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="directory containing the two builds")
    parser.add_argument("--client-cpu", type=int, required=True)
    parser.add_argument("--server-cpu", type=int, required=True)
    parser.add_argument("--rounds", type=int, default=16)
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--abba", action="store_true",
                        help="rotate cases after four launches, once each order has run")
    args = parser.parse_args()
    if not __debug__ or args.pairs < 1 or args.pairs % 2 or args.rounds < 1:
        parser.error("enable assertions and use positive rounds and a positive even pair count")
    if args.abba and args.pairs % (2 * len(workloads())):
        parser.error(f"--abba requires a multiple of {2 * len(workloads())} pairs")
    cores = {args.client_cpu, args.server_cpu}
    if len(cores) != 2 or not cores <= os.sched_getaffinity(0):
        parser.error("choose two distinct available cores")
    run(args)
