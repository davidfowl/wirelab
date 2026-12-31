"""Block two chunked writers, observe both exits and check capacity after expiry."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import time

from conformance.run import HOST, TIMEOUT, equal, read_exact, reply
from conformance.writer_pressure import WINDOW, WRITE_SECONDS, queued
from spec.vigil.check import judge_producer
from tests.library import outcomes as host
from .check import ROOT, identity

CHUNK = b"10000\r\n" + b"x" * 65536 + b"\r\n"
HOLD = host.GET % b"/hold"
REPORTS = {f"{mark} {i}": f"{mark}({i})" for mark in ("failed", "refused") for i in (1, 2)}
REPORTS.update(ResponseTimeout="timeout", Cancelled="cancelled")


def prefix(reader, start, reset=False):
    """RFC 9112 §§7.1, 8. Neither a last chunk nor a successor may follow failure.

    With reset, the connection must end in a reset, and otherwise in an ordinary close.
    """
    # A buffered read that ends in an error loses the bytes before it. read1 returns them first.
    read = getattr(reader, "read1", reader.read)
    count, at, part, ended = 0, 0, start, False
    while True:
        if part != CHUNK[at:at + len(part)]:
            raise ValueError(f"unexpected stream bytes in chunk at {count}")
        count += len(part)
        at = (at + len(part)) % len(CHUNK)
        try:
            part = read(len(CHUNK) - at)
        except ConnectionResetError:
            part, ended = b"", True
        if not part:
            break
    equal(ended, reset, "a reset seen by the client")
    if count < 8:
        raise ValueError("missing first payload byte")
    return count


def recover(server, events, start):
    # Neither handler may finish until the other has entered.
    with server.connect(HOLD) as first, server.connect(HOLD) as second:
        server.expect("entered", "entered")
        elapsed = (time.monotonic() - start) * 1000
        events.extend(["entered", "entered"])
        server.tell("release")
        events.append("release")
        host.read_ok(first)
        host.read_ok(second)
        server.expect("Completed", "Completed")
        events.extend(["completed", "completed"])
    server.stop("Drained")
    events.append("drained")
    return elapsed


def observe(command, cancel, reset, row):
    events = row["events"]
    with host.Server(command, workers=2, memory=host.MEMORY, grace=host.SHORT if cancel else 5000,
                     write_ms=host.LONG if cancel else WRITE_SECONDS * 1000) as server, ExitStack() as stack:
        streams, ports = [], []
        for i in (1, 2):
            peer = stack.enter_context(socket.socket())
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, WINDOW)
            peer.settimeout(TIMEOUT)
            peer.connect((HOST, server.port))
            ports.append((server.port, peer.getsockname()[1]))
            if i == 1:
                start = time.monotonic()
            peer.sendall(host.GET % (b"/stream/pressure/%d" % i) + HOLD)
            reader = stack.enter_context(peer.makefile("rb", buffering=0))
            reply(reader, {"status": 200, "coding": "chunked"}, b"")
            initial = read_exact(reader, 8)
            if initial != CHUNK[:8]:
                raise ValueError(f"unexpected first chunk {initial!r}")
            streams.append((reader, initial))

        time.sleep(.100)
        row["queued_bytes"] = [queued(pair) for pair in ports]
        events.append("queued")
        if not server.lines.empty():
            raise ValueError(f"early report {server.next()!r}")
        if cancel:
            start = time.monotonic()
            server.tell("stop")
            events.append("stop")
        for n in range(6):
            line = server.next()
            if n == 0:
                row["first_ms"] = (time.monotonic() - start) * 1000
            if line not in REPORTS:
                raise ValueError(f"unexpected report {line!r} after {events}")
            events.append(REPORTS[line])
        if cancel:
            server.wait_stopped("TimedOut")
            events.append("expired")
        ended = time.monotonic()
        row["last_ms"] = (ended - start) * 1000
        if not cancel:
            # Keep both original readers paused throughout recovery.
            row["recovery_ms"] = recover(server, events, ended)
        row["prefix_bytes"] = [prefix(reader, initial, reset) for reader, initial in streams]


def run(server, binary, buffered=False):
    before = identity(server, binary)
    command = ["dotnet", binary] if server == "C#" else [binary]
    command.append("--outcomes-buffered" if buffered else "--outcomes")
    rows = []
    record = dict(server=server + (" buffered" if buffered else ""), builds=before, observations=rows)
    try:
        for mode in ("timeout", "cancel"):
            rows.append(dict(mode=mode, events=[]))
            # A server resets the connection when it gives up on a reply (spec/TEARDOWN.md).
            # Blood's standard library has no call for that yet (#436).
            observe(command, mode == "cancel", reset=server != "Blood", row=rows[-1])
        if identity(server, binary) != before:
            raise ValueError("build changed during check")
        judge_producer(rows, independent_metrics=server == "C#")
    except Exception as error:
        # Keep the observed prefix even if the host stops or Vigil rejects it.
        print(json.dumps(dict(record, failure=type(error).__name__)), flush=True)
        raise
    print(json.dumps(record), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blood", type=Path, default=ROOT / "tests/library/blood/checks")
    parser.add_argument("--csharp", type=Path, default=Path(__file__).parent / "csharp/bin/Release/net11.0/Producer.dll")
    parser.add_argument("--rattle", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--mode", choices=("native", "compat"), default="native",
                        help="compat runs without Rattle and makes no native verdict claim")
    args = parser.parse_args()
    run("Blood", args.blood)
    run("C#", args.csharp)
    if args.mode == "native":
        run("Rattle", args.rattle)
        run("Rattle", args.rattle, buffered=True)
