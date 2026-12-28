"""Count leases on a real idle socket using disposable builds of the public library."""
import os
from pathlib import Path
import socket
import time
from tempfile import TemporaryDirectory

from bench.csharp.idle_buffers.build import ROOT, build_probe
from bench.csharp.idle_buffers.capacity.run import child, send
from bench.csharp.idle_buffers.input.check import BODY, GET
from bench.csharp.idle_buffers.run import TIMEOUT, answer
from bench.library import exchange

INPUT = ROOT / "bench/csharp/idle_buffers/input"
POOL = "ArrayPool<byte>.Shared"


def build(tree, omit):
    # Use the existing identity tracker for input, partial lines and output.
    # The tracker always clears actual returns, including the negative control.
    changes = []
    for name, expected in (("Wire.cs", 7), ("ResponseBuffer.cs", 5)):
        source = (ROOT / "src/csharp" / name).read_text()
        if source.count(POOL) != expected:
            raise ValueError("review buffer leases")
        traced = source.replace(POOL, "Leases")
        if omit:
            traced = traced.replace("clearArray: true", "clearArray: false")
        changes.append((name, source, traced))
    anchor = "// One instance owns the unread bytes"
    probe = (INPUT / "Leases.cs.in").read_text()
    changes.extend([
        ("Wire.cs", anchor, probe + "\n" + anchor),
        ("Wire.cs", "if (!ready.IsCompleted) ReleaseBuffers();",
         "if (!ready.IsCompleted) { ReleaseBuffers(); Leases.Park(); }"),
    ])
    program = tree.parent / "Program.cs.in"
    program.write_text((INPUT / program.name).read_text().replace("Leases.Sample", "Leases.Idle").replace(
        "using var listener", 'AppContext.SetSwitch("Http11.PortableSockets", bool.Parse(args[1]));\nusing var listener'))
    build_probe(tree, [program], changes)


def audit(tree, portable):
    with child(sorted(os.sched_getaffinity(0)), "dotnet", tree / "publish/Probe.dll", "8", str(portable)) as server:
        address = ("127.0.0.1", int(answer(server)))

        def sample(live, rents, parks, final=False):
            deadline = time.monotonic() + TIMEOUT
            while True:
                if not final:
                    send(server, live)
                actual, taken, given, omitted, parked = map(int, answer(server).split())
                if omitted:
                    raise ValueError("clear request omitted")
                if parked >= parks or final or time.monotonic() > deadline:
                    break
                time.sleep(.005)
            if (actual, taken, given, parked) != (live, rents, rents - live, parks):
                raise ValueError(f"unexpected leases {actual} {taken} {given} parked {parked}")

        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            sample(0, 0, 1)
            peer.sendall(GET[:1])
            sample(2, 2, 1)  # request and partial line, no response yet
            before = int(time.time())
            peer.sendall(GET[1:])
            exchange(reader, "C#", before, False, BODY)
            sample(0, 3, 2)
            before = int(time.time())
            peer.sendall(GET)
            exchange(reader, "C#", before, False, BODY)
            sample(0, 5, 3)
            server.stdin.close()
            sample(0, 5, 3, final=True)


def check(work):
    for name in ("current", "omit"):
        tree = work / name
        build(tree, name == "omit")
        for portable in (False, True):
            try:
                audit(tree, portable)
            except ValueError as exc:
                if name != "omit" or str(exc) != "clear request omitted":
                    raise
            else:
                if name == "omit":
                    raise RuntimeError("missing clear escaped")
            print("portable" if portable else "default",
                  "lease counts passed" if name == "current" else "missing clear rejected")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("reply checks require assertions")
    with TemporaryDirectory() as folder:
        check(Path(folder))
