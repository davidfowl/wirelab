"""Portable graceful-stop schedules with an out-of-band host control pipe."""
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time
from contextlib import ExitStack

from run import CASES, HOST, TIMEOUT, child, equal, fetch, read_exact, reply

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


def sockets(pid):
    # Linux diagnostic for the adapter process only. Never emit descriptor
    # numbers, socket identifiers or peer addresses in the report.
    result = []
    for item in (Path("/proc") / str(pid) / "fd").iterdir():
        try:
            target = os.readlink(item)
        except FileNotFoundError:
            continue
        if target.startswith("socket:["):
            result.append(target)
    return result


def socket_report(samples):
    # The runtime can own unrelated sockets, even before the first accept.
    # Identify the additional sockets at the three-client barrier.
    acquired = set(samples["paused"]) - set(samples["ready"])
    if len(acquired) != 3:
        raise ValueError("could not identify three live client sockets")
    if acquired.intersection(samples["stopped"]):
        raise ValueError("an accepted socket survived the stopped report")
    return {name: {"descriptors": len(values), "distinct": len(set(values))}
            for name, values in samples.items()}


def check_grace(waiting, status, duration):
    # Check all peers together. Serial EOF checks would miss a worker
    # canceled early if another worker waited until the real deadline.
    if select.select([*waiting, status], [], [], max(0, duration))[0]:
        raise ValueError("active exchange ended before release or deadline")


def pause(proc, sock, reader, phase):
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
    elif phase == "continue":
        sock.sendall(CONTINUE)
        reply(reader, {"status": 100})
    else:
        raise ValueError(f"unknown phase {phase}")


def finish(sock, reader, phase, expire):
    if phase == "write":
        # Keep the TCP window shut through expiry. Read the queued prefix
        # only after the host reports completion.
        if not expire:
            body_prefix(reader, False)
        return
    if not expire:
        if phase == "stream":
            final = b"3\r\none\r\n0\r\n\r\n"
            equal(read_exact(reader, len(final)), final, "chunk completion")
        else:
            if phase == "continue":
                sock.sendall(b"done" + NEXT)
            reply(reader, {"status": 200, "length": 4, "data": "done",
                           "fields": {"connection": "close"}})
    equal(reader.read(1), b"", "no extra status, bytes or fabricated completion")


def schedule(command, phase, expire, measure=False, port=0):
    with socket.socket() as reserve:
        reserve.bind((HOST, port))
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
        samples = {}
        if measure:
            samples["ready"] = sockets(proc.pid)
        idle = []
        active = []
        if phase not in ("empty", "full"):
            # A completed round trip distinguishes an idle slot from a TCP
            # connection waiting in the kernel backlog.
            for suffix in (b"", b"GET /next HTTP/1.1\r\nHost:"):
                sock, reader = connect()
                sock.sendall(fetch(b"/probe") + suffix)
                reply(reader, {"status": 200, "length": 2, "data": "ok"})
                idle.append(reader)
        if phase != "empty":
            phases = ("stream",) * 3 if phase == "full" else (phase,)
            for kind in phases:
                sock, reader = connect(kind == "write")
                pause(proc, sock, reader, kind)
                active.append((sock, reader, kind))
        if measure:
            samples["paused"] = sockets(proc.pid)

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
        waiting = [sock for sock, _, kind in active if kind != "write"]
        check_grace(waiting, proc.stdout, 0)

        signal(proc, "wait" if expire else "release")
        if expire:
            check_grace(waiting, proc.stdout, start + grace / 1000 - 0.05 - time.monotonic())
        for sock, reader, kind in active:
            finish(sock, reader, kind, expire)
        observe(proc, "stopped TimedOut 0" if expire else "stopped Drained 0")
        elapsed = time.monotonic() - start
        if measure:
            samples["stopped"] = sockets(proc.pid)
        for _, reader, kind in active:
            if kind == "write" and expire:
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
        report = {"stop_ms": round(elapsed * 1000, 1), "restart": True}
        if measure and phase != "empty":
            report["sockets"] = socket_report(samples)
        return report


def observe_cases(cases, command, port, measure=False):
    for case in cases:
        try:
            phase, expire = case["phase"], case["expire"]
            if type(expire) is not bool or (phase == "empty" and expire):
                raise ValueError("invalid shutdown outcome")
            equal(case["id"], f"shutdown.{phase}.{'expire' if expire else 'finish'}", "schedule")
            report = schedule(command, phase, expire, measure, port)
        except Exception as exc:
            yield dict(id=case["id"], passed=False, error=str(exc))
            return
        yield dict(id=case["id"], passed=True, schedules=1, **report)


if __name__ == "__main__":
    args = sys.argv[1:]
    measure = args[:1] == ["--sockets"]
    if measure:
        args = args[1:]
    if len(args) < 2 or args[0] != "--":
        sys.exit("usage: python conformance/shutdown.py [--sockets] -- ADAPTER [ARG ...]")
    cases = [c for c in json.loads(CASES.read_text())["cases"] if c["id"].startswith("shutdown.")]
    if not cases:
        sys.exit("missing shutdown schedules")
    for result in observe_cases(cases, args[1:], 0, measure):
        print(json.dumps(result), flush=True)
        if not result["passed"]:
            sys.exit(1)
