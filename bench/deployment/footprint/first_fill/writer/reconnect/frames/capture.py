"""Measure the parked chain, then check every original socket can finish."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
import time

from bench.deployment.footprint import run
from .. import run as turnover
from ....checked.native.check import GET
from ...growth.run import PAYLOAD
from comparison.boundary.run import receive
from .edit import ARMS

N = turnover.PEERS
SLOTS = N + 24


def schedule(scratch=False):
    if scratch:
        for batch, order in enumerate((("stock", "scratch"), ("scratch", "stock")), 1):
            for width in (0, 1, 256, 257) if batch == 1 else (257, 256, 1, 0):
                for arm in order:
                    yield batch, arm, width > 0, width
        return
    for batch, order in enumerate((ARMS, ARMS[::-1]), 1):
        for arm in order:
            for split in (False, True) if batch == 1 else (True, False):
                yield batch, arm, split


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def measure(root, batch, arm, split, width=None):
    host = root / arm / "host"
    lib = host / "Http11.dll"
    exe = host / "Store.dll"
    port = run.PORT
    row = dict(batch=batch, arm=arm, split=split, library=digest(lib), host=digest(exe))
    if width is not None:
        row["width"] = width
    if width and width >= 2:
        head = GET[:-2] + b"X:" + b"a" * (width - 2)
        tail = b"\r\n\r\n"
    else:
        head, tail = (GET[:1], GET[1:]) if split else (b"", GET)
    with run.port_lock(port), run.child(["dotnet", exe, str(port), str(SLOTS)]) as server, ExitStack() as stack:
        run.ready(server)
        run.store(port, PAYLOAD)
        peers = []
        for _ in range(N):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), timeout=5))
            reader = stack.enter_context(peer.makefile("rb"))
            peers.append((peer, reader))
            peer.sendall(GET)
            receive(reader, 200, PAYLOAD)
        if split:
            for peer, _ in peers:
                peer.sendall(head)
        # Allow the pending operation to start, then check it in the heap.
        time.sleep(.2)
        row["before"] = run.sample(server.pid, port)
        run.check(row["before"], N)
        if width is not None:
            row["pssKiB"] = run.memory(server.pid, "smaps_rollup", "Pss")
        row["prior"] = run.counters(server, "sample")
        row["collected"] = run.counters(server, "collect")
        dump = run.inspect(root, server, [])
        row.update({k: dump[k] for k in ("buffers", "frames", "waits", "serverGC", "heaps")})
        row["after"] = run.sample(server.pid, port)
        run.check(row["after"], N)
        for peer, reader in peers:
            peer.sendall(tail)
            receive(reader, 200, PAYLOAD)
        row["checked"] = 2 * len(peers)
    if digest(exe) != row["host"] or digest(lib) != row["library"]:
        raise ValueError("changed build")
    return row


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    scratch = sys.argv[2:] == ["--scratch"]
    if sys.argv[2:] and not scratch:
        raise ValueError("unexpected arguments")
    with (root / ("scratch.jsonl" if scratch else "frames.jsonl")).open("x") as log:
        for case in schedule(scratch):
            print(case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=log, flush=True)
