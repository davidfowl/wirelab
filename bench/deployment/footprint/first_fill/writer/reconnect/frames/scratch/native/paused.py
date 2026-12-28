"""Measure successive prefixes of a single GET on each ordinary Native AOT socket."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sys
import time

from bench.deployment.footprint.conserve import run as host
from ....report import require
from ....run import PEERS
from .check import PAYLOAD, eof
from .run import artifacts, schedule

# No read boundaries are assumed. Finish each prefix on every socket
# before starting the pause. The same second GET spans all three stops.
STEPS = (("warm", b""), ("first", eof.GET[:1]),
         ("short", eof.GET[1:-2] + b"X:" + b"a" * 254), ("grown", b"a"))
PAUSE = 200_000_000


def ordinary():
    for batch, _, arm in schedule():
        if not arm.endswith("-probe"):
            yield batch, arm


def measure(root, batch, arm):
    build = "stock" if arm == "repeat" else arm
    with host.host(root / build, "stock", False) as (proc, _), ExitStack() as stack:
        ids = host.identity(proc.pid)
        require(len(ids) == 1, "expected single process")
        binary = host.digest(Path(f"/proc/{proc.pid}/exe"))
        host.store(host.PORT, PAYLOAD)
        peers = []
        for _ in range(PEERS):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", host.PORT), timeout=5))
            reader = stack.enter_context(peer.makefile("rb"))
            peers.append((peer, reader))
            peer.sendall(eof.GET)
            eof.boundary.receive(reader, 200, PAYLOAD)

        samples = {}
        clock = host.process_clock(proc.pid)
        for name, prefix in STEPS:
            if prefix:
                for peer, _ in peers:
                    peer.sendall(prefix)
            start = time.monotonic_ns()
            time.sleep(PAUSE / 1e9)
            samples[name] = dict(wait_ns=time.monotonic_ns() - start, peers=host.connected(ids),
                                 pss=host.pss(ids), cpu_ns=clock())
        for peer, reader in peers:
            peer.sendall(b"\r\n\r\n" + eof.GET)
            eof.boundary.receive(reader, 200, PAYLOAD)
            eof.boundary.receive(reader, 200, PAYLOAD)
        cpu = clock() - samples["warm"]["cpu_ns"]
        require(host.identity(proc.pid) == ids, "host changed")
        return dict(batch=batch, server=arm, binary=binary, samples=samples, cpu_ns=cpu,
                    peers=host.connected(ids), checked=3 * len(peers))


def capture(root):
    if not __debug__ or os.sched_getaffinity(0) != {0, 1, 2, 3} or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("expected assertions and four CPUs")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unexpected GC configuration")
    pins = artifacts(root)
    with (root / "trials.jsonl").open() as original:
        require(json.loads(next(original)) == pins, "expected the same builds")
    with (root / "paused.jsonl").open("x") as log:
        for case in ordinary():
            print(case, flush=True)
            row = measure(root, *case)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    require(artifacts(root) == pins, "changed binary")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve())
