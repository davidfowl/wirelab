"""Compare watch startup using only the fixture's own Linux TCP sockets."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import struct
import sys
from time import monotonic_ns

from . import upload_clock as clock, vacancy_gate
from ..gates import require

PINS = {"armed": vacancy_gate.ARMED, "parent": vacancy_gate.PARENT}
# Linux UAPI tcp_info: state, unacked, sacked, total_retrans.
INFO = struct.Struct("=B23xII68xI")


def info(sock):
    return INFO.unpack(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, INFO.size))


class Probe:
    def __init__(self, stack, row):
        self.stack = stack
        self.samples = row["tcp"] = []

    def __call__(self, listener):
        self.listener = self.stack.enter_context(listener.dup())
        require(self.listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1, "listen")
        require(self.pending() == 0, "initial queue")

    def pending(self):
        state, pending, backlog, _ = info(self.listener)
        require(state == 10 and backlog == 128, "listener TCP_INFO")
        return pending

    def before(self):
        self.samples.append([self.pending(), monotonic_ns()])

    def after(self, peer):
        state, _, _, retries = info(peer)
        require(state == 1, "client TCP_INFO")
        self.samples[-1].extend([retries, self.pending(), monotonic_ns()])


def plan(reverse):
    cases = [(name, n, delay) for i, (n, delay) in enumerate(clock.plan(False))
             for name in (reversed(PINS) if i % 2 else PINS)]
    return cases[::-1] if reverse else cases


def capture(path, binaries, reverse):
    require(__debug__ and sys.platform == "linux" and os.sched_getaffinity(0) == {0, 1}, "host")
    require(clock.slow.WORKERS == 8, "workers")
    apps = dict(zip(PINS, binaries, strict=True))
    with path.open("x") as out:
        for name, n, delay in plan(reverse):
            binary = apps[name].resolve()
            require(sha256(binary.read_bytes()).hexdigest() == PINS[name], "build")
            row = dict(name=name, sha256=PINS[name], watches=n, delay_ms=delay)
            try:
                with ExitStack() as stack:
                    clock.trial(binary, row, Probe(stack, row))
            except (ValueError, OSError, AssertionError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
            require(sha256(binary.read_bytes()).hexdigest() == PINS[name], "build changed")


def review(row, name, n, delay):
    require(row["name"] == name, "order")
    number, longest, total, fresh, first, second = clock.review(row, n, delay, PINS[name])
    end = 0
    events = []
    for i, ((a, b), sample) in enumerate(zip(row["connect"], row["tcp"], strict=True), 1):
        before, start, retries, after, stop = sample
        require(all(type(x) is int and x >= 0 for x in sample), "TCP_INFO")
        require(end <= start <= a <= b <= stop, "sampling window")
        end = stop
        if b-a >= 10**9 or retries:
            events.append((i, before, retries, after, round((b-a)/1e6, 3)))
    require(end <= row["get"][0][0], "probe after write")
    return number, longest, total, fresh, events


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    p.add_argument("--capture", nargs=2, type=Path, metavar=("ARMED", "PARENT"))
    p.add_argument("--reverse", action="store_true")
    args = p.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    rows = map(json.loads, args.path.read_text().splitlines())
    for row, case in zip(rows, plan(args.reverse), strict=True):
        index, longest, total, fresh, events = review(row, *case)
        print(*case, index, *(round(t/1e6, 3) for t in (longest, total, fresh)), events)
