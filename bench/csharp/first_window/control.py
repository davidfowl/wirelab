"""Recheck ordered replies on the measured DLLs and force specific first reads separately."""
from contextlib import contextmanager
import http.client
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from tests.interop import port_lock
from .build import ARMS

HEAD = b"GET /control/links HTTP/1.1\r\nHost: local\r\n\r\n"
LAST = b"GET /missing HTTP/1.1\r\nHost: local\r\nConnection: close\r\n\r\n"


def event(proc, expected):
    if not select.select([proc.stdout], [], [], 8)[0]:
        raise TimeoutError(expected)
    value = proc.stdout.readline().strip().decode()
    if value != expected:
        raise ValueError((value, expected))
    return value


@contextmanager
def origin(root, mode):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        address = reserve.getsockname()
    command = ["dotnet", root / mode / "Store.dll", str(address[1]), "1"]
    with port_lock(address[1]), subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                               bufsize=0) as proc:
        try:
            # The first successful connect is the actual operation.
            for _ in range(150):
                try:
                    peer = socket.create_connection(address, timeout=8)
                except ConnectionRefusedError:
                    if proc.poll() is not None:
                        raise RuntimeError("store exited")
                    time.sleep(.05)
                else:
                    with peer:
                        yield proc, peer
                    return
            raise TimeoutError("not listening")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def response(reader, status, body, close):
    line = reader.readline()
    if not line.startswith(f"HTTP/1.1 {status} ".encode()):
        raise ValueError(line)
    headers = http.client.parse_headers(reader)
    if (headers.get_all("content-length") != [str(len(body))] or "transfer-encoding" in headers or
            headers.get_all("connection", []) != (["close"] if close else []) or reader.read(len(body)) != body):
        raise ValueError("body or framing")
    if close and reader.read(1):
        raise ValueError("extra bytes")


def check(root, mode, case):
    trace = mode == "trace"
    events = []
    with origin(root, mode) as (proc, peer), peer.makefile("rb") as reader:
        if trace:
            events.append(event(proc, "before"))
        if case != "late":
            peer.sendall({"pipe": HEAD + LAST, "split": HEAD[:1]}.get(case, HEAD))
        if trace:
            proc.stdin.write(b"bypass\n" if case == "bypass" else b"go\n")
            if case == "late":
                events.append(event(proc, "returned"))
            events.append(event(proc, "waiting" if case in ("bypass", "late") else "positive"))
        if case in ("split", "late"):
            if not trace:
                time.sleep(.02)
            peer.sendall(HEAD[1:] if case == "split" else HEAD)
        response(reader, 200, b"abc", False)
        if case != "pipe":
            if trace:
                events.append(event(proc, "waiting"))
            peer.sendall(LAST)
        response(reader, 404, b"", True)
        if trace and select.select([proc.stdout], [], [], .02)[0]:
            raise ValueError("unexpected wait")
    print(mode, case, "200 404 EOF", *events, flush=True)


if __name__ == "__main__":
    for arm in (*ARMS, "trace"):
        for name in ("queued", "late", "split", "pipe"):
            check(Path(sys.argv[1]).resolve(), arm, name)
    check(Path(sys.argv[1]).resolve(), "trace", "bypass")
