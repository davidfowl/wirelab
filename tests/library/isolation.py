"""Check listener progress, capacity and state sharing over real HTTP/1.1 sockets."""
from contextlib import ExitStack
from http.client import parse_headers
from pathlib import Path
import select
import socket
from tempfile import TemporaryDirectory
from time import monotonic

from comparison.boundary.run import PORTS, programs
from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

TIMEOUT = 6
WINDOW = 1
CAPACITY = {"csharp": 128, "blood": 8, "rattle": 8}
CLOSE = b"Connection: close\r\n"
FINAL = request(b"GET", b"/", CLOSE)


def connect(stack, address):
    peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
    return peer, stack.enter_context(peer.makefile("rb"))


def finish(reader, data=HELLO):
    assert response(reader, 200, data)["Connection"].lower() == "close"
    assert reader.read(1) == b""


def probe(address, idle, full=False):
    with ExitStack() as stack:
        held = []
        for _ in range(idle):
            peer, reader = connect(stack, address)
            peer.sendall(request(b"GET", b"/"))
            assert response(reader, 200, HELLO).get("Connection", "").lower() != "close"
            held.append((peer, reader))
        other, result = connect(stack, address)
        other.sendall(FINAL)
        if full:
            # The OS can queue a TCP handshake. Only an HTTP reply counts.
            assert not select.select([other], [], [], 0.1)[0], "exceeded connection limit"
            first, reader = held.pop()
            first.sendall(FINAL)
            finish(reader)
            first.shutdown(socket.SHUT_WR)
        start = monotonic()
        other.settimeout(WINDOW)
        finish(result)
        assert monotonic() - start < WINDOW, (address, idle)
        # Prove the first clients were still alive and reusable.
        for peer, reader in held:
            peer.sendall(FINAL)
            finish(reader)
            peer.shutdown(socket.SHUT_WR)


def shared(address):
    with ExitStack() as stack:
        a, first = connect(stack, address)
        key = b"/connections"
        a.sendall(request(b"PUT", key, b"Content-Length: 3\r\n") + b"one")
        response(first, 201, b"")
        b, second = connect(stack, address)
        b.settimeout(WINDOW)
        b.sendall(request(b"GET", key))
        response(second, 200, b"one")
        b.sendall(request(b"PUT", key, b"Content-Length: 3\r\n") + b"two")
        assert second.readline().startswith(b"HTTP/1.1 204 ")
        headers = parse_headers(second)
        assert "Content-Length" not in headers and "Transfer-Encoding" not in headers
        a.sendall(request(b"GET", key, CLOSE))
        finish(first, b"two")
        b.sendall(request(b"GET", key, CLOSE))
        finish(second, b"two")


def main():
    if not __debug__:
        raise RuntimeError("run without -O")
    for name, (cmd, port) in EXAMPLES.items():
        address = ("127.0.0.1", port)
        limit = CAPACITY[name]
        with server(cmd + [str(port)], port):
            for held in (1, 4, limit - 1):
                for _ in range(3):
                    probe(address, held)
                print(name, held, "idle, 3 complete independent replies before release")
            probe(address, limit, full=True)
            print(name, "recovered after releasing one of", limit, "connections")
    with TemporaryDirectory() as work:
        for name, cmd in programs(Path(work)).items():
            with server(cmd, PORTS[name]):
                shared(("127.0.0.1", PORTS[name]))
                print(name, "shared updates across live connections")


if __name__ == "__main__":
    main()
