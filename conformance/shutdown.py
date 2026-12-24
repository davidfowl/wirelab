"""Portable graceful-stop schedules with an out-of-band host control pipe."""
import json
import select
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from run import HOST, TIMEOUT, child, equal, fetch, read_exact, reply

CONTINUE = (b"POST /echo HTTP/1.1\r\nHost: example.org\r\n"
            b"Expect: 100-continue\r\nContent-Length: 4\r\n\r\n")
NEXT = fetch(b"/next")
LENGTH = 16 * 1024 * 1024


def body_prefix(reader, expire):
    count = 0
    while True:
        data = reader.read(65536)
        if not data:
            break
        count += len(data)
        if count > LENGTH or data != b"w" * len(data):
            raise ValueError("unexpected output after fixed-length prefix")
    if expire:
        if not 0 < count < LENGTH:
            raise ValueError(f"expected truncated body, got {count} bytes")
    else:
        equal(count, LENGTH, "graceful write length")
    return count


def signal(proc, command):
    proc.stdin.write(command.encode("ascii") + b"\n")
    proc.stdin.flush()


def observe(proc, expected):
    result = bytearray()
    deadline = time.monotonic() + TIMEOUT
    while len(result) < 128:
        if not select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
            raise TimeoutError(f"waiting for {expected}")
        byte = proc.stdout.read(1)
        if not byte or byte == b"\n":
            break
        result.extend(byte)
    equal(bytes(result), expected.encode("ascii"), "host control")


def schedule(command, phase, expire):
    with socket.socket() as reserve:
        reserve.bind((HOST, 0))
        address = reserve.getsockname()
    grace = 1000 if expire else 5000
    port = address[1]
    with child(command + [str(port), str(grace)], port, stdin=subprocess.PIPE,
               stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin, ExitStack() as stack:
        def connect(small_window=False):
            sock = stack.enter_context(socket.socket())
            sock.settimeout(TIMEOUT)
            if small_window:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 32768)
            sock.connect(address)
            return sock, stack.enter_context(sock.makefile("rb", buffering=0))

        observe(proc, "ready")
        # A completed round trip distinguishes an idle slot from a TCP connection
        # waiting in the kernel backlog. Warm one more slot for a partial head.
        idle = []
        for suffix in (b"", b"GET /next HTTP/1.1\r\nHost:"):
            sock, reader = connect()
            sock.sendall(fetch(b"/probe") + suffix)
            reply(reader, {"status": 200, "length": 2, "data": "ok"})
            idle.append(reader)

        sock, reader = connect(phase == "write")
        if phase == "write":
            sock.sendall(fetch(b"/write") + NEXT)
            reply(reader, {"status": 200, "length": LENGTH, "data": ""})
            observe(proc, "writing")
        elif phase == "stream":
            sock.sendall(fetch(b"/stream") + NEXT)
            reply(reader, {"status": 200, "coding": "chunked", "data": "1\r\nd\r\n"})
        elif phase == "held":
            sock.sendall(fetch(b"/held") + NEXT)
            observe(proc, "entered")
        else:
            sock.sendall(CONTINUE)
            reply(reader, {"status": 100})

        start = time.monotonic()
        signal(proc, "stop")
        observe(proc, "draining")
        try:
            with socket.create_connection(address, TIMEOUT):
                raise ValueError("listener still accepting TCP connections")
        except ConnectionRefusedError:
            pass
        for other in idle:
            equal(other.read(1), b"", "idle or partial head EOF")
        waiting = [proc.stdout] if phase == "write" else [sock, proc.stdout]
        if select.select(waiting, [], [], 0)[0]:
            raise ValueError("active exchange ended before release or deadline")

        signal(proc, "wait" if expire else "release")
        if phase == "write":
            # Keep the TCP window shut through expiry. Await the host's own
            # completion before collecting any remaining kernel-buffered bytes.
            if not expire:
                body_prefix(reader, False)
        elif not expire:
            if phase == "stream":
                final = b"3\r\none\r\n0\r\n\r\n"
                equal(read_exact(reader, len(final)), final, "chunk completion")
            else:
                if phase == "continue":
                    sock.sendall(b"done" + NEXT)
                reply(reader, {"status": 200, "length": 4, "data": "done",
                               "fields": {"connection": "close"}})
        if phase != "write":
            equal(reader.read(1), b"", "no extra status, bytes or fabricated completion")
        observe(proc, "stopped TimedOut 0" if expire else "stopped Drained 0")
        elapsed = time.monotonic() - start
        if phase == "write" and expire:
            body_prefix(reader, True)
        if expire and elapsed < grace / 1000 - 0.05:
            raise ValueError("shutdown expired prematurely")
        if elapsed > grace / 1000 + 1:
            raise TimeoutError("shutdown exceeded grace and scheduling allowance")

        signal(proc, "restart")
        observe(proc, "ready")
        fresh, result = connect()
        fresh.sendall(fetch(b"/probe"))
        reply(result, {"status": 200, "length": 3, "data": "new"})
        signal(proc, "stop")
        equal(result.read(1), b"", "restarted idle EOF")
        observe(proc, "stopped Drained 0")
        equal(proc.wait(timeout=TIMEOUT), 0, "adapter exit")
        equal(proc.stdout.read(1), b"", "unexpected host events")
        return round(elapsed * 1000, 1)


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "--":
        sys.exit("usage: python conformance/shutdown.py -- ADAPTER [ARG ...]")
    for phase in ("held", "stream", "continue", "write"):
        for expire in (False, True):
            key = f"shutdown.{phase}.{'expire' if expire else 'finish'}"
            try:
                elapsed = schedule(sys.argv[2:], phase, expire)
            except Exception as exc:
                sys.exit(f"{key}: {exc}")
            print(json.dumps({"id": key, "stop_ms": elapsed, "restart": True}), flush=True)
