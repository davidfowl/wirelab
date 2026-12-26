"""Check input leases across quiet sockets, a synchronized return and retirement."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import time

from bench.library import exchange
from ..build import build_probe
from ..capacity.run import child, send
from ..run import TIMEOUT, answer
from .build import CLEANUP, READ, WAIT
from .check import GET, BODY

HERE = Path(__file__).resolve().parent
# With eight slots the watcher can select only one peer per batch.
COUNT = 8
POOL = "ArrayPool<byte>.Shared"
RENT = ".Rent(Http11.Limits.ReadBufferBytes)"
GIVE = ".Return(input, clearArray: true);"


def build(work, kind):
    changes = [] if kind == "stock" else [CLEANUP]

    def edit(old, new):
        changes.append(("Wire.cs", old, new))

    anchor = "// One instance owns the unread bytes"
    edit(anchor, (HERE / "Leases.cs.in").read_text() + "\n" + anchor)
    edit(POOL + RENT, "Leases" + RENT)
    edit(POOL + GIVE, "Leases" + GIVE)
    if kind != "stock":
        wait = WAIT.replace(POOL + RENT, "Leases" + RENT).replace(POOL + GIVE, "Leases" + GIVE)
        if kind == "omit":
            wait = wait.replace("clearArray: true", "clearArray: false")
        edit(READ, wait)
    edit("var retiring = waiting;", "Leases.Cancelled(input);\n            var retiring = waiting;")
    build_probe(work / kind, [HERE / "Program.cs.in"], changes)


def audit(tree, kind):
    held = COUNT if kind == "stock" else 0
    with child(sorted(os.sched_getaffinity(0)), "dotnet", tree / "publish/Probe.dll", str(COUNT)) as server:
        address = ("127.0.0.1", int(answer(server)))

        def sample(stage, expected):
            if expected is not None:
                send(server, expected)
            live, rents, returns, omitted, retired = map(int, answer(server).split())
            if live != (expected or 0) or rents - returns != live:
                raise ValueError("unbalanced input leases")
            if omitted:
                raise ValueError("clear request omitted")
            print(kind, stage, live, rents, returns, retired)
            return retired

        with ExitStack() as stack:
            def connect():
                peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
                return peer, stack.enter_context(peer.makefile("rb"))

            peers = [connect() for _ in range(COUNT)]
            # Complete one exchange per socket before the scan. No socket
            # can be retired for a waiter because the backlog is empty.
            for part in (GET, GET[1:]):
                before = int(time.time())
                if part != GET:
                    for peer, _ in peers:
                        peer.sendall(GET[:1])
                    sample("one-byte prefix", COUNT)
                for peer, _ in peers:
                    peer.sendall(part)
                for _, reader in peers:
                    exchange(reader, "C#", before, False, BODY)
                if sample("parked", held):
                    raise ValueError("unexpected retirement")

            before = int(time.time())
            extra, reader = connect()
            extra.sendall(GET)
            exchange(reader, "C#", before, False, BODY)
            if sample("after admission", held) != 1:
                raise ValueError("expected a single retirement")
        server.stdin.close()
        sample("drained", None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--replay-build", action="store_true", help="reuse already built diagnostic apps")
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    for name in ("stock", "wait", "omit"):
        if not args.replay_build:
            build(args.work.resolve(), name)
        try:
            audit(args.work / name, name)
        except ValueError as exc:
            if name != "omit" or str(exc) != "clear request omitted":
                raise
            print("negative control rejected:", exc)
        else:
            if name == "omit":
                raise ValueError("missed omitted clear request")
