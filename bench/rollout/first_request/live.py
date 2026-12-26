"""Observe one target GET per child on an inherited loopback listener."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import time

from ..receipts.capture import binaries
from ..run import valid_marker
from ..receipts.replay import require
from .replay import MATRIX, verify, report

# Linux tcp_info.tcpi_unacked on a listener counts completed handshakes
# waiting for accept. Same observation as tests/library/activation/failover.
QUEUE = struct.Struct("=8x16xI")
WAIT = 15
MAX_WIRE = 2048
CONTINUE = b"HTTP/1.1 100 Continue\r\n\r\n"
START = b"GET /?first HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
EXPECT = b"Content-Length: 1\r\nExpect: 100-continue\r\n"


def pending(listener):
    require(listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1, "listener closed")
    return QUEUE.unpack(listener.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, QUEUE.size))[0]


def collect(peer, mark):
    result = bytearray()
    mark("read")
    while len(result) <= MAX_WIRE:
        try:
            block = peer.recv(MAX_WIRE + 1 - len(result))
        except ConnectionResetError:
            mark("reset")
            break
        if not block:
            mark("eof")
            break
        if not result:
            mark("first_byte")
        result.extend(block)
    require(len(result) <= MAX_WIRE, "response exceeded probe limit")
    return bytes(result)


def trial(command, build, schedule, prime=False):
    start = time.monotonic_ns()
    events = {}

    def mark(event):
        events[event] = time.monotonic_ns() - start

    def stop():
        mark("stop")
        worker.stdin.close()
        worker.stdin = None
        mark("signalled")

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        address = listener.getsockname()
        if prime:
            ready = stack.enter_context(socket.create_connection(address, timeout=WAIT))
            ready.sendall(b"GET /?ready HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
            mark("marker_sent")
        mark("open")
        peer = stack.enter_context(socket.create_connection(address, timeout=WAIT))
        mark("connected")
        require(pending(listener) == 1 + prime, "unexpected queue length")
        mark("queued")
        fd = listener.fileno()
        mark("launch")
        worker = stack.enter_context(subprocess.Popen(
            [*command, str(address[1]), build, str(fd), "receipts"], pass_fds=(fd,),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE))
        try:
            deadline = time.monotonic() + WAIT
            while pending(listener):
                require(worker.poll() is None and time.monotonic() < deadline, "no accept observed")
                time.sleep(.001)
            require(worker.poll() is None and not select.select([peer], [], [], 0)[0],
                    "client closed or readable before GET")
            mark("dequeued")
            marker = {}
            if prime:
                wire = collect(ready, lambda event: mark("marker_" + event))
                require(valid_marker(wire, build), "priming request failed")
                marker["marker"] = wire.decode("ascii")
                mark("primed")
            head = START + (EXPECT if schedule == "continued" else b"")
            if schedule != "partial":
                head += b"\r\n"
            if schedule == "drop":
                # Forward the request but withhold the validated final response.
                client, relay = socket.socketpair()
                for end in (client, relay):
                    stack.enter_context(end)
                    end.settimeout(WAIT)
                client.sendall(head)
                require(relay.recv(len(head), socket.MSG_WAITALL) == head, "short relay request")
                mark("forward")
            if schedule == "stop-first":
                stop()
            mark("send")
            try:
                peer.sendall(head)
            except (BrokenPipeError, ConnectionResetError):
                mark("send_failed")
            else:
                mark("sent")
            if schedule in ("send-first", "partial"):
                stop()
            if schedule == "continued":
                interim = stack.enter_context(peer.makefile("rb", buffering=0))
                require(b"".join(interim.readline(MAX_WIRE) for _ in range(2)) == CONTINUE, "no grant")
                mark("continue")
                stop()
                # This wait gives the monitor a turn. It cannot witness gate closure.
                time.sleep(.025)
                mark("body")
                peer.sendall(b"x")
                mark("body_sent")
            wire = collect(peer, mark)
            if schedule == "drop":
                relay.shutdown(socket.SHUT_WR)
                require(client.recv(1) == b"", "control delivered data")
                mark("client_eof")
            if schedule in ("baseline", "drop"):
                stop()
            stdout, _ = worker.communicate(timeout=WAIT)
            mark("report")
            words = stdout.decode("ascii").split()
            require(worker.returncode == 0 and len(words) == 4 and words[0] == "Drained" and
                    words[2:] == ["Posts", "0"], "invalid probe report")
            require(pending(listener) == 0, "queue changed")
            return dict(build=build, schedule=schedule, ns=events,
                        calls=int(words[1]), wire=wire.decode("ascii"), **marker)
        finally:
            if worker.poll() is None:
                worker.kill()


def capture(server, old, new, archive, prime=False):
    if server == "C#":
        require(os.environ.get("DOTNET_PROCESSOR_COUNT") == "2", "use DOTNET_PROCESSOR_COUNT=2")
    commands, hashes = binaries(server, old, new)
    with archive.open("x") as stream:
        print(json.dumps(dict(server=server, builds=hashes)), file=stream, flush=True)
        for build, schedule in MATRIX:
            row = trial(commands[build], build, schedule, prime)
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    require(binaries(server, old, new)[1] == hashes, "probe changed during capture")
    report(verify(archive))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=("C#", "Blood", "Rattle"))
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--prime", action="store_true")
    args = parser.parse_args()
    capture(args.server, args.old, args.new, args.archive, args.prime)
