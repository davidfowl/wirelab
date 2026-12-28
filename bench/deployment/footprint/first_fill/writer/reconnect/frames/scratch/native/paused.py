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
DIRECT = (STEPS[0], ("grown", b"".join(chunk for _, chunk in STEPS)))
PAUSE = 200_000_000


def ordinary():
    for batch, _, arm in schedule():
        if not arm.endswith("-probe"):
            yield batch, arm


def followup():
    for batch, arm in ordinary():
        yield batch, arm, DIRECT
    for batch, _, arm in schedule():
        if arm.endswith("-probe"):
            for layout in ((STEPS, DIRECT) if batch == 1 else (DIRECT, STEPS)):
                yield batch, arm, layout


def measure(root, batch, arm, steps=STEPS):
    probe = arm.endswith("-probe")
    build = arm.removesuffix("-probe")
    if build == "repeat":
        build = "stock"
    with host.host(root / build, "stock", probe) as (proc, config), ExitStack() as stack:
        if probe:
            require(config == {"GCConserveMem": "0"}, "unexpected probe configuration")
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
        for name, prefix in steps:
            if prefix:
                for peer, _ in peers:
                    peer.sendall(prefix)
            start = time.monotonic_ns()
            time.sleep(PAUSE / 1e9)
            samples[name] = dict(wait_ns=time.monotonic_ns() - start, peers=host.connected(ids),
                                 pss=host.pss(ids), cpu_ns=clock())
            if probe:
                samples[name]["gc"] = host.run.counters(proc, "sample")
        for peer, reader in peers:
            peer.sendall(b"\r\n\r\n" + eof.GET)
            eof.boundary.receive(reader, 200, PAYLOAD)
            eof.boundary.receive(reader, 200, PAYLOAD)
        cpu = clock() - samples["warm"]["cpu_ns"]
        require(host.identity(proc.pid) == ids, "host changed")
        return dict(batch=batch, server=arm, binary=binary, samples=samples, cpu_ns=cpu,
                    peers=host.connected(ids), checked=3 * len(peers))


def capture(root, extra):
    if not __debug__ or os.sched_getaffinity(0) != {0, 1, 2, 3} or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("expected assertions and four CPUs")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unexpected GC configuration")
    pins = artifacts(root)
    with (root / "trials.jsonl").open() as original:
        require(json.loads(next(original)) == pins, "expected the same builds")
    output = "followup.jsonl" if extra else "paused.jsonl"
    with (root / output).open("x") as log:
        for case in (followup() if extra else ordinary()):
            print(case[:2], flush=True)
            row = measure(root, *case)
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    require(artifacts(root) == pins, "changed binary")


if __name__ == "__main__":
    if sys.argv[2:] not in ([], ["--followup"]):
        raise ValueError("unexpected arguments")
    capture(Path(sys.argv[1]).resolve(), bool(sys.argv[2:]))
