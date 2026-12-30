"""Expire three active exchanges and replace the listener using the same upload credit."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import select
import socket
import subprocess
from time import monotonic_ns, sleep

from bench.deployment.footprint.memory import snapshot, split
from bench.library import memory, process_clock
from bench.occupancy.retention import owned, pending
from conformance.run import HOST, TIMEOUT, child, equal, reply
from spec.vigil.check import judge_mixed_stop
from tests.interop import port_lock
from tests.library import outcomes as host
from ..check import ROOT, identity
from ..producer import prefix
from .run import CLOSE, HERE, OK, POST, pause

GRACE_MS = 1000
CYCLES = 16


def tell(proc, word):
    proc.stdin.write((word + "\n").encode())
    proc.stdin.flush()


def receive(proc, word):
    if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError(f"waiting for {word}")
    parts = proc.stdout.readline().decode().split()
    equal(parts[:1], [word], "listener report")
    return parts[1:]


def fetch(port, final):
    with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(POST)
        reply(reader, {"status": 100})
        peer.sendall(b"abcd" + (CLOSE if final else b""))
        reply(reader, OK, b"ok")
        if final:
            reply(reader, OK, b"ok")
            equal(reader.read(1), b"", "fresh pipelined EOF")


def pressure(stack, port, pid, row):
    downloads = [pause(stack, port) for _ in range(2)]
    sleep(.1)
    peer = stack.enter_context(socket.create_connection((HOST, port), TIMEOUT))
    reader = stack.enter_context(peer.makefile("rb"))
    peer.sendall(POST)
    reply(reader, {"status": 100})
    peer.sendall(b"a")
    with socket.create_connection((HOST, port), TIMEOUT) as other:
        other.sendall(POST)
        host.read_head(other, 503)
    outputs = pending(pid, [sock for _, sock in downloads])
    row["queued"] = [size for _, size in outputs.values()]
    # Match the partially received upload independently of descriptor order.
    here = f"0100007F:{port:04X}"
    there = f"0100007F:{peer.getsockname()[1]:04X}"
    [upload] = [int(fields[9]) for line in Path(f"/proc/{pid}/net/tcp").read_text().splitlines()
                if (fields := line.split())[1:4] == [here, there, "01"]]
    active = {upload, *(inode for inode, _ in outputs.values())}
    if len(active) != 3 or not active <= owned(pid):
        raise ValueError("missing active sockets")
    return active, downloads, reader


def generation(proc, port, index, final, pages, reset):
    if index:
        tell(proc, "restart")
    row = dict(generation=index + 1)
    [available] = receive(proc, "ready")
    row["ready"] = int(available)
    start = monotonic_ns()
    fetch(port, final)
    row["fetch_ns"] = monotonic_ns() - start
    with ExitStack() as stack:
        if not final:
            active, downloads, reader = pressure(stack, port, proc.pid, row)
        tell(proc, "credit")
        [credit] = receive(proc, "credit")
        row["credit"] = int(credit)
        row["before_kib"] = memory(proc.pid, "smaps_rollup", "Pss")
        cpu = process_clock(proc.pid)
        before = cpu()
        start = monotonic_ns()
        tell(proc, "stop")
        status, left, complete, cancelled, refused, total = receive(proc, "stopped")
        row.update(stop_ns=monotonic_ns() - start, status=status, returned=int(left),
                   outcomes=list(map(int, (complete, cancelled, refused, total))))
        if not final:
            row["cpu_ns"] = cpu() - before
            row["survivors"] = len(active & owned(proc.pid))
            row["after_kib"] = memory(proc.pid, "smaps_rollup", "Pss")
            if pages:
                row["maps_kib"] = split(*snapshot(proc.pid), None)["parts"]
            equal(reader.read(1), b"", "partial upload EOF")
            row["prefix"] = [prefix(stream, b"", reset) for stream, _ in downloads]
    return row


def run(name, binary, *, pages=False):
    build = identity(name, binary)
    port = host.free_port()
    command = (["dotnet"] if name == "C#" else []) + [binary, "--mixed-stop", str(port),
                                                       str(GRACE_MS), str(CYCLES + 1)]
    rows = []
    with port_lock(port), child(command, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for i in range(CYCLES + 1):
            row = generation(proc, port, i, i == CYCLES, pages, reset=name != "Blood")
            rows.append(dict(server=name, builds=build, **row))
            print(json.dumps(rows[-1]), flush=True)
        equal(proc.wait(TIMEOUT), 0, "adapter exit")
        equal(proc.stdout.read(), b"", "extra listener reports")
    equal(identity(name, binary), build, "unchanged native build")
    judge_mixed_stop(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, default=HERE / "blood/mixed")
    parser.add_argument("--rattle", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--csharp", type=Path, default=HERE / "csharp/bin/Release/net11.0/Mixed.dll")
    parser.add_argument("--csharp-pages", action="store_true", help="repeat only C# with mapping samples after each expiry")
    parser.add_argument("--mode", choices=("native", "compat"), default="native",
                        help="compat runs without Rattle and makes no native verdict claim")
    args = parser.parse_args()
    if args.csharp_pages:
        run("C#", args.csharp.resolve(strict=True), pages=True)
        raise SystemExit
    for name, binary in (("Blood", args.blood), ("Rattle", args.rattle), ("C#", args.csharp)):
        if name != "Rattle" or args.mode == "native":
            run(name, binary.resolve(strict=True))
