"""Measure idle storage and the next request on the same sockets."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import random
import select
import socket
import subprocess
import sys
import time

from bench.library import exchange, memory, process_clock
from .resident import resident

COUNTERS = "completed allocated managed last_heap last_fragmented last_committed gen0 gen1 gen2 workers".split()
KINDS = ("stock", "repeat", "compact", "return")
TIMEOUT = 15


def answer(server):
    if not select.select([server.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError("server did not report")
    line = server.stdout.readline()
    if not line:
        raise RuntimeError("server exited early")
    return line


def sample(server, completed, collect):
    server.stdin.write("collect\n" if collect else "sample\n")
    server.stdin.flush()
    values = dict(zip(COUNTERS, map(int, answer(server).split()), strict=True))
    if values["completed"] != completed:
        raise ValueError(f"Expected {completed} completed, got {values['completed']}")
    return dict(**values, pss_kib=memory(server.pid, "smaps_rollup", "Pss"), **resident(server.pid))


def drive(peers, size, rounds, close=False):
    body = b"abc" if size == 3 else bytes(size)
    connection = b"Connection: close\r\n" if close else b""
    request = f"GET /{size} HTTP/1.1\r\nHost: localhost\r\n".encode() + connection + b"\r\n"
    for _ in range(rounds):
        for i in range(0, len(peers), 4):
            group = peers[i:i+4]
            before = int(time.time())
            for peer, _ in group:
                peer.sendall(request)
            for _, reader in group:
                exchange(reader, "C#", before, close, body)


def trial(dll):
    server = subprocess.Popen(["dotnet", dll], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        port = int(answer(server))
        cpu = process_clock(server.pid)
        peers = []
        completed = 0
        with ExitStack() as opened:
            for stage, count, size, rounds in (
                ("start", 0, 0, 0), ("four", 4, 3, 64), ("open", 1000, 3, 1),
                ("warm", 1000, 3, 12), ("reuse", 1000, 3, 12), ("medium", 1000, 1024, 6),
                ("large", 1000, 65536, 2), ("closed", 1000, 3, 1),
            ):
                while len(peers) < count:
                    peer = opened.enter_context(socket.create_connection(("127.0.0.1", port), TIMEOUT))
                    peers.append((peer, opened.enter_context(peer.makefile("rb"))))
                start = time.monotonic_ns()
                baseline = cpu()
                if rounds:
                    drive(peers, size, rounds, close=stage == "closed")
                used = cpu() - baseline
                elapsed = time.monotonic_ns() - start
                completed += count * rounds
                if stage == "closed":
                    opened.close()
                # Let outcome counters and connection cleanup catch up after the last read.
                time.sleep(0.1)
                for collect in (False, True):
                    yield dict(stage=stage, forced=int(collect), requests=count * rounds,
                               cpu_ns=used, elapsed_ns=elapsed, **sample(server, completed, collect))
        server.stdin.close()
        if server.wait(timeout=TIMEOUT):
            raise RuntimeError("server failed to drain")
    finally:
        if server.poll() is None:
            server.kill()
        server.wait()
        server.stdout.close()
        server.stdin.close()


def main():
    if not __debug__:
        raise RuntimeError("response checks require assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--rounds", type=int, default=6)
    args = parser.parse_args()
    rng = random.Random(296)
    writer = None
    for number in range(1, args.rounds + 1):
        for order, kind in enumerate(rng.sample(KINDS, len(KINDS)), 1):
            dll = args.work / ("stock" if kind == "repeat" else kind) / "publish/Probe.dll"
            print(number, kind, file=sys.stderr)
            for result in trial(dll):
                row = dict(round=number, order=order, kind=kind, **result)
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()


if __name__ == "__main__":
    main()
