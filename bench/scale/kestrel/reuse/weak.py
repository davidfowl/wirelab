"""Observe string lifetimes separately from the uninstrumented heap and timing runs."""
from contextlib import ExitStack
import json
from pathlib import Path
import select
import shutil
import socket
import struct
import subprocess
import sys
import time

from bench.library import exchange
from comparison.boundary.run import PORTS, TIMEOUT
from conformance.run import child
from tests.interop import port_lock
from ..dated.build import compile_project, digest
from .quiet import LONG, SHORT

N = 128


def build(work):
    project = work / "tree/bench/weak"
    project.mkdir(exist_ok=True)
    shutil.copy(project.parent / "paired/Paired.csproj", project / "Weak.csproj")
    shutil.copy(Path(__file__).with_name("Weak.cs.in"), project / "Program.cs")
    compile_project(project, work / "weak")


def snapshot(process):
    time.sleep(.25)
    process.stdin.write(b"?")
    if not select.select([process.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError("no counters")
    return struct.unpack("<iii", process.stdout.read(12))


def trial(work, name):
    host = work / "weak"
    lib = work / name / "Http11.dll"
    shutil.copy(lib, host / lib.name)
    port = PORTS["C#"]
    args = ["dotnet", str(host / "Weak.dll"), str(port)]
    def send(peer, reader, wire, last):
        before = int(time.time())
        peer.sendall(wire)
        exchange(reader, "C#", before, last, bytes(range(3)))

    with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                bufsize=0) as process, process.stdin, ExitStack() as stack:
        if snapshot(process) != (0, 0, 0):
            raise ValueError("unexpected initial samples")
        peers = []
        for _ in range(N):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), TIMEOUT))
            reader = stack.enter_context(peer.makefile("rb"))
            send(peer, reader, LONG, False)
            peers.append((peer, reader))
        held = snapshot(process)
        for peer, reader in peers:
            send(peer, reader, SHORT.replace(b"Connection: close\r\n", b""), False)
        changed = snapshot(process)
        for peer, reader in peers:
            send(peer, reader, SHORT, True)
        closed = snapshot(process)
        if any(stage[0] != N for stage in (held, changed, closed)):
            raise ValueError("unexpected request count")
        return dict(name=name, library=digest(lib), host=digest(host / "Weak.dll"),
                    held=held, changed=changed, closed=closed)


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("enable assertions")
    work = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ["build"]:
        build(work)
    elif sys.argv[2:] == ["run"]:
        for name in ("stock", "shared", "shared", "stock"):
            print(json.dumps(trial(work, name)), flush=True)
    else:
        raise ValueError("expected build or run")
