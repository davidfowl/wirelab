"""Check other sockets while the producer pauses after a suspended write."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from bench.csharp.dispatch import PROBE, collect, event
from conformance.run import HOST, TIMEOUT, child, equal, fetch, fixed, read_exact, reply
from ...dispatch import PEERS, WINDOW_MS
from ...run import setting

PAYLOAD = bytes(range(256)) * 32768


def measure(binary, runtime, mode):
    cmd = ["dotnet", str(binary), mode]
    with setting(runtime), ExitStack() as stack:
        proc = stack.enter_context(child(cmd, 0, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0))
        address = HOST, int(event(proc))

        def warm(owner=False):
            peer = stack.enter_context(socket.socket())
            peer.settimeout(TIMEOUT)
            if owner:
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32768)
            peer.connect(address)
            peer.sendall(fetch(b"/probe"))
            with peer.makefile("rb") as reader:
                fixed(reader, b"ok")
            return peer

        owner = warm(True)
        pending = {warm(): bytearray() for _ in range(PEERS)}
        owner.sendall(fetch(b"/pressure", close=True))
        # No owner reads until the pending await is confirmed. Require it
        # to remain suspended for a further interval without draining.
        equal(event(proc), "suspended", "write suspension")
        if select.select([proc.stdout], [], [], .05)[0]:
            raise ValueError("producer resumed before drain")
        reader = stack.enter_context(owner.makefile("rb", buffering=0))
        reply(reader, {"status": 200, "length": len(PAYLOAD) + 4}, PAYLOAD)
        name, thread, pool = event(proc).split()
        equal(name, "resumed", "producer resumed")
        if pool not in ("True", "False"):
            raise ValueError("invalid thread event")

        start = time.monotonic()
        for peer in pending:
            peer.sendall(PROBE)
        deadline = start + WINDOW_MS / 1000
        collect(pending, deadline)
        time.sleep(max(0, deadline - time.monotonic()))
        stalled = len(pending)
        if select.select([owner], [], [], 0)[0]:
            raise ValueError("owner finished before release")
        release = time.monotonic()
        proc.stdin.write(b"release\n")
        collect(pending, release + TIMEOUT)
        equal(len(pending), 0, "unanswered after release")
        equal(read_exact(reader, 4), b"done", "producer suffix")
        equal(reader.read(1), b"", "owner EOF")
        recovered = time.monotonic()
        proc.stdin.write(b"stop\n")
        equal(proc.wait(TIMEOUT), 0, "listener exit")
        return dict(runtime=runtime, wait=mode, bytes_before_pause=len(PAYLOAD),
                    thread=int(thread), pool=int(pool == "True"), probes=PEERS,
                    window_ms=WINDOW_MS, complete=PEERS-stalled, pending=stalled,
                    observed_ms=round((release-start)*1000, 3),
                    recovery_ms=round((recovered-release)*1000, 3))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Pressure.dll beside the Http11.dll under test")
    parser.add_argument("--runtime", choices=("default", "nospin", "inline", "handoff"), default="default")
    args = parser.parse_args()
    rows = []
    for mode in ("async", "sync"):
        row = measure(args.binary, args.runtime, mode)
        if not rows:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
        rows.append(row)
    for row in rows:
        equal(row["complete"], PEERS, f"{row['wait']} completions before release")


if __name__ == "__main__":
    main()
