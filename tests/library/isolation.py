"""Check listener progress, capacity and state sharing over real HTTP/1.1 sockets."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import select
import socket
from tempfile import TemporaryDirectory
from time import monotonic

from comparison.boundary.run import PORTS, programs, receive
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
        partial = b"/upload"
        length = b"Content-Length: 3\r\n"
        a.sendall(request(b"PUT", key, length) + b"one")
        receive(first, 201, b"")
        b, second = connect(stack, address)
        b.settimeout(WINDOW)
        b.sendall(request(b"GET", key))
        receive(second, 200, b"one")

        # A is in a known body read phase until we supply the last byte.
        a.sendall(request(b"PUT", partial, length + b"Expect: 100-continue\r\n"))
        receive(first, 100, b"")
        a.sendall(b"ab")
        b.sendall(request(b"PUT", key, length) + b"two")
        receive(second, 204, b"")
        a.sendall(b"c")
        receive(first, 201, b"")
        a.sendall(request(b"GET", key, CLOSE))
        receive(first, 200, b"two")
        assert first.read(1) == b""
        b.sendall(request(b"GET", partial, CLOSE))
        receive(second, 200, b"abc")
        assert second.read(1) == b""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--nginx", type=Path)
    args = parser.parse_args()
    if bool(args.go_origin) != bool(args.nginx):
        parser.error("provide both --go-origin and --nginx to include production engines")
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
        for name, cmd in programs(Path(work), args.go_origin, args.nginx).items():
            with server(cmd, PORTS[name]):
                shared(("127.0.0.1", PORTS[name]))
                print(name, "shared updates during idle keep-alive and paused PUT")


if __name__ == "__main__":
    main()
