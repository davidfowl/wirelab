"""Two paused downloads must leave upload credit and unrelated progress intact."""
import argparse
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import select
import socket
from time import monotonic_ns, sleep

from bench.library import memory, process_clock
from conformance.run import HOST, TIMEOUT, equal, line, read_exact, reply
from conformance.writer_pressure import PROBE_SECONDS, WINDOW, queued
from spec.vigil.check import judge_mixed
from tests.interop import server
from tests.library import outcomes as host
from ..check import ROOT, identity

HERE = Path(__file__).resolve().parent
GET = host.GET % b"/ok"
CLOSE = GET[:-2] + b"Connection: close\r\n\r\n"
POST = host.POST % b"/ok" + host.FIXED + host.EXPECT + b"\r\n"
PIECE = b"x" * 65536
PENDING = 2 * (len(PIECE) + len(b"10000\r\n\r\n"))
OK = {"status": 200, "length": 2}


@contextmanager
def listener(name, binary, control):
    if name == "Rattle":
        limits = 4 if control else f"4:{PENDING}"
        with host.Server([binary, "--outcomes-buffered"], workers=2, memory=limits) as app:
            yield app.port, app.child.pid
            if not control:
                # Two downloads with successors, two full POSTs and a fresh GET.
                app.stop("Drained", "Overloaded", *(["Completed"] * 7))
    else:
        port = host.free_port()
        cmd = ["dotnet", binary] if name == "C#" else [binary, "inherit" if control else str(PENDING)]
        with server([*cmd, str(port)], port) as proc:
            yield port, proc.pid


def pause(stack, port):
    peer = stack.enter_context(socket.socket())
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
    peer.settimeout(TIMEOUT)
    peer.connect((HOST, port))
    peer.sendall(host.GET % b"/pieces/large" + CLOSE)
    reader = stack.enter_context(peer.makefile("rb"))
    reply(reader, {"status": 200, "coding": "chunked"}, b"")
    return reader, peer


def resume(reader):
    # No extensions or trailers in this fixture. Check every boundary,
    # including the transition to the pipelined reply (RFC 9112 §§7.1, 9.3).
    for _ in range(128):
        equal(line(reader), b"10000", "chunk length")
        if read_exact(reader, len(PIECE)) != PIECE:
            raise ValueError("lost or changed download bytes")
        equal(line(reader), b"", "chunk CRLF")
    equal(read_exact(reader, 5), b"0\r\n\r\n", "last chunk")
    reply(reader, OK, b"ok")
    equal(reader.read(1), b"", "successor EOF")


def exchange(port, pid, control):
    events = []
    row = dict(events=events, mode="blocked" if control else "mixed")
    cpu = process_clock(pid)
    with ExitStack() as stack:
        streams = [pause(stack, port) for _ in range(2)]
        pairs = [(port, peer.getsockname()[1]) for _, peer in streams]
        sleep(.1)
        row["queued"] = [queued(pair) for pair in pairs]
        events.extend(["queued"] * 2)
        begin = cpu()
        start = monotonic_ns()
        with socket.create_connection((HOST, port), TIMEOUT) as held, held.makefile("rb") as first:
            held.sendall(POST)
            if control:
                if select.select([held], [], [], PROBE_SECONDS)[0]:
                    raise ValueError("inherited four-byte target unexpectedly allowed progress")
                row["blocked_ns"] = monotonic_ns() - start
                row["pending"] = [queued(pair) for pair in pairs]
                return row
            reply(first, {"status": 100})
            events.append("continued")
            held.sendall(b"a")
            # RFC 9110 §10.1.1. A refusal must be the first response here.
            with socket.create_connection((HOST, port), TIMEOUT) as other:
                other.sendall(POST)
                host.read_head(other, 503)
                events.append("refused")
            row["held_pss_kib"] = memory(pid, "smaps_rollup", "Pss")
            held.sendall(b"bcd")
            reply(first, OK, b"ok")
            events.append("completed")
            # Use the same connection, so the prior reservation must be gone.
            held.sendall(POST)
            reply(first, {"status": 100})
            held.sendall(b"efgh")
            reply(first, OK, b"ok")
            events.append("reused")
        row["upload_ns"] = monotonic_ns() - start
        row["cpu_ns"] = cpu() - begin
        row["pending"] = [queued(pair) for pair in pairs]
        events.extend(["stillQueued"] * 2)
        for reader, _ in streams:
            resume(reader)
            events.append("resumed")
    start = monotonic_ns()
    with socket.create_connection((HOST, port), TIMEOUT) as probe, probe.makefile("rb") as reader:
        probe.sendall(CLOSE)
        reply(reader, OK, b"ok")
        equal(reader.read(1), b"", "recovery EOF")
    events.append("recovered")
    row["recovery_ns"] = monotonic_ns() - start
    row["after_pss_kib"] = memory(pid, "smaps_rollup", "Pss")
    return row


def run(name, binary):
    build = identity(name, binary)
    rows = []
    for control in ([False] if name == "C#" else [True, False]):
        with listener(name, binary, control) as (port, pid):
            rows.append(exchange(port, pid, control))
    equal(identity(name, binary), build, "unchanged build")
    result = dict(server=name, builds=build, observations=rows)
    print(json.dumps(result), flush=True)
    judge_mixed(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, default=HERE / "blood/mixed")
    parser.add_argument("--rattle", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--csharp", type=Path, default=HERE / "csharp/bin/Release/net11.0/Mixed.dll")
    args = parser.parse_args()
    for name, binary in (("Blood", args.blood), ("Rattle", args.rattle), ("C#", args.csharp)):
        run(name, binary.resolve(strict=True))
