"""Measure quiet connections before their first GET and between two GETs."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import time

from comparison.boundary.run import receive
from ..run import SIZE, fingerprints, launch, snapshot

ENGINES = ("shared", "blood", "nginx", "rattle")


def sockets(pids):
    count = 0
    for pid in pids:
        for fd in Path(f"/proc/{pid}/fd").iterdir():
            try:
                count += os.readlink(fd).startswith("socket:[")
            except FileNotFoundError:
                continue
    return count


def quiet(builds, name, diagnostic=None):
    with launch(builds, name) as (proc, port, pids), ExitStack() as stack:
        time.sleep(1)
        ready = snapshot(proc, pids)
        baseline = sockets(pids)
        peers = []
        for i in range(SIZE):
            peers.append(stack.enter_context(socket.create_connection(("127.0.0.1", port), 5)))
            if (i + 1) % 50 == 0:
                time.sleep(.01)

        def sample():
            time.sleep(1)
            if sockets(pids) - baseline != SIZE:
                raise RuntimeError("expected all idle sockets on the server")
            return snapshot(proc, pids)

        cold = sample()
        if diagnostic:
            diagnostic(proc.pid)
        reads = [stack.enter_context(peer.makefile("rb")) for peer in peers]
        for closing in (False, True):
            field = b"Connection: close\r\n" if closing else b""
            for peer in peers:
                peer.sendall(b"GET /control/links HTTP/1.1\r\nHost: localhost\r\n" + field + b"\r\n")
            for reader in reads:
                receive(reader, 200, b"abc")
                if closing and reader.read(1):
                    raise RuntimeError("expected EOF after second GET")
            if not closing:
                warm = sample()
        return dict(server=name, ready_kib=ready, cold_kib=cold, warm_kib=warm, checked=2 * SIZE)


def order(names=ENGINES):
    for i in range(len(names)):
        for offset in (0, 1, -1, 2):
            yield i + 1, names[(i + offset) % len(names)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("the GET checks require assertions")
    before = fingerprints(args.builds)
    with args.results.open("x") as out:
        for number, name in order():
            row = quiet(args.builds, name)
            print(json.dumps(dict(round=number, **row)), file=out, flush=True)
    if before != fingerprints(args.builds):
        raise RuntimeError("build changed")
