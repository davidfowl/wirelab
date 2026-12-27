"""Observe one quiet gap with a spare waiter and without one."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import subprocess
import time

from bench.soak.run import BUDGET
from conformance.run import HOST, TIMEOUT, child, equal, fields, line, read_exact
from ..report import require
from ..room.eight.refund.parked.capture import available, connect, pins
from .capture import decode, MODES

CASES = [(mode, n) for mode in MODES for n in (1, 2)]


def collect(app, mode, workers):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(app.resolve()), str(port), str(workers), str(BUDGET), mode]
    with child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peer = connect(stack, port, proc)
            equal(available(peer), BUDGET, "credit")
            time.sleep(1.25)
            sock, reader = peer
            sock.sendall(b"GET /settle?returns HTTP/1.1\r\nHost: a\r\n\r\n")
            equal(line(reader)[:13], b"HTTP/1.1 200 ", "snapshot")
            size, = fields(reader)[b"content-length"]
            counters = decode(read_exact(reader, int(size)), mode, workers)
            sock.shutdown(socket.SHUT_WR)
            equal(reader.read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    return counters


def check(rows, mode, workers):
    require(len(rows) == workers and all(len(row) == 7 and
            all(type(v) is int and v >= 0 for v in row) for row in rows), "control workers")
    # One initial GET, then a snapshot on that connection. The
    # connection can be parked before the first request arrives.
    g, a, r, s, b, d, t = map(sum, zip(*rows, strict=True))
    require(g >= 2, "missing visits")
    if workers == 1:
        require(a == r == b == d == t == 0 and s == 1, "last worker guard")
    else:
        require(a == r > 0, "no completed first cleanup")
        if mode == "two":
            require(b == d > 0, "no completed retry")
        else:
            require(b == d == t == 0, "unexpected retry")
    require(all(r <= a and a+s <= g and d <= b and b+t <= r
                for g, a, r, s, b, d, t in rows), "worker attribution")


def original(rows, mode, workers):
    again = int(mode == "two")
    expected = [2, 0, 0, 1, 0, 0, 0] if workers == 1 else [2, 1, 1, 0, again, again, 0]
    return list(map(sum, zip(*rows, strict=True))) == expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    app = parser.parse_args().app
    digest, = pins("Rattle", app)
    misses = 0
    for mode, workers in CASES:
        counters = collect(app, mode, workers)
        print(json.dumps(dict(mode=mode, sha256=digest, workers=counters)), flush=True)
        check(counters, mode, workers)
        misses += not original(counters, mode, workers)
        require(pins("Rattle", app) == [digest], "changed listener")
    raise SystemExit(int(misses > 0))
