"""Bounded retained-memory snapshots. Verify every same-socket restart after collection."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import time

from bench.library import exchange, memory
from bench.paired.run import allocated
from comparison.boundary.run import PORTS, TIMEOUT
from conformance.run import child
from tests.interop import port_lock
from ..dated.run import hashes

COUNT = 10_000
ORDER = ("stock", "shared", "shared", "stock") * 2
LONG = b"GET /" + b"a"*63 + b" HTTP/1.1\r\nHost: " + b"a"*60 + b".org\r\n\r\n"
SHORT = b"GET /control/Links HTTP/1.1\r\nHost: example.net\r\nConnection: close\r\n\r\n"


def sample(proc):
    # The quiet host responds to the same out-of-band command with
    # GC.GetTotalMemory(true), not the cumulative allocation counter.
    return dict(live=allocated(proc), pss=memory(proc.pid, "smaps_rollup", "Pss"),
                rss=memory(proc.pid, "smaps_rollup", "Rss"))


def trial(folder, name, index, count):
    port = PORTS["C#"]
    host = folder / name
    pins = hashes(host)
    args = ["dotnet", str(host / "Paired.dll"), "C#", str(port), "3", "quiet"]
    with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                bufsize=0) as proc, proc.stdin, ExitStack() as stack:
        empty = sample(proc)
        peers = []
        start = time.monotonic_ns()
        for _ in range(count):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), TIMEOUT))
            reader = stack.enter_context(peer.makefile("rb"))
            before = int(time.time())
            peer.sendall(LONG)
            exchange(reader, "C#", before, False, bytes(range(3)))
            peers.append((peer, reader))
        full = time.monotonic_ns()
        time.sleep(.25)
        quiet = sample(proc)
        resume = time.monotonic_ns()
        for peer, reader in peers:
            before = int(time.time())
            peer.sendall(SHORT)
            exchange(reader, "C#", before, True, bytes(range(3, 6)))
        done = time.monotonic_ns()
        if hashes(host) != pins or proc.poll() is not None:
            raise ValueError("build or process changed")
        return dict(index=index, name=name, pins=pins, empty=empty, quiet=quiet, resumed=len(peers),
                    fill_ns=full-start, wait_ns=resume-full, drain_ns=done-resume)


if __name__ == "__main__":
    if not __debug__ or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise ValueError("enable assertions and set DOTNET_PROCESSOR_COUNT=2")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("mode", choices=("smoke", "full"))
    args = parser.parse_args()
    smoke = args.mode == "smoke"
    for i, name in enumerate(ORDER[:2] if smoke else ORDER):
        print(json.dumps(trial(args.folder.resolve(), name, i, 128 if smoke else COUNT),
                         separators=(",", ":")), flush=True)
