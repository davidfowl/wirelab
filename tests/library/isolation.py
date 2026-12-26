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
from tests.library.idle_slots import FULL, SLOTS as CAPACITY, idle

TIMEOUT = 6
WINDOW = 1
QUIET = 0.25
CLOSE = b"Connection: close\r\n"
FINAL = request(b"GET", b"/", CLOSE)


def connect(stack, address):
    peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
    return peer, stack.enter_context(peer.makefile("rb"))


def finish(reader, data=HELLO):
    assert response(reader, 200, data)["Connection"].lower() == "close"
    assert reader.read(1) == b""


def wait_for_reply(peer, reader, start):
    peer.settimeout(WINDOW)
    finish(reader)
    elapsed = monotonic() - start
    assert elapsed < WINDOW, f"waiter took {elapsed:.3f} s"


def probe(address, count):
    with ExitStack() as stack:
        held = []
        for _ in range(count):
            peer, reader = connect(stack, address)
            peer.sendall(request(b"GET", b"/"))
            assert response(reader, 200, HELLO).get("Connection", "").lower() != "close"
            held.append((peer, reader))
        start = monotonic()
        other, result = connect(stack, address)
        other.sendall(FINAL)
        wait_for_reply(other, result, start)
        # Below capacity, no idle connection may be retired to make room.
        for peer, reader in held:
            peer.sendall(FINAL)
            finish(reader)
            peer.shutdown(socket.SHUT_WR)


class OverCapacity(AssertionError):
    """The extra client received a complete reply before a slot was released."""


def capacity(address, limit):
    # A TCP handshake can sit in the backlog. A 100 confirms admission,
    # and withholding the body keeps this connection ineligible for idle retirement.
    upload = request(b"POST", b"/echo", b"Content-Length: 1\r\nExpect: 100-continue\r\n")
    with ExitStack() as stack:
        held = []
        for _ in range(limit):
            peer, reader = connect(stack, address)
            peer.sendall(upload)
            receive(reader, 100, b"")
            held.append((peer, reader))

        other, result = connect(stack, address)
        other.sendall(FINAL)
        early = bool(select.select([other], [], [], QUIET)[0])
        if early:
            finish(result)  # EOF, reset or a wrong reply must fail the control too.

        start = monotonic()
        for index, (peer, reader) in enumerate(held):
            peer.sendall(b"x")
            fields = response(reader, 200, b"x")
            waiting = index == 0 and not early
            if waiting and fields.get("Connection", "").lower() == "close":
                # C# makes room for the waiter with a finished reply (#264).
                assert reader.read(1) == b""
            else:
                assert fields.get("Connection", "").lower() != "close", "closed with nobody waiting"
                peer.sendall(FINAL)
                finish(reader)
            peer.shutdown(socket.SHUT_WR)
            if waiting:
                # The remaining uploads must still be live when the waiter finishes.
                wait_for_reply(other, result, start)

        # A lost holder also frees a slot. Only diagnose excess service if
        # every original upload could still finish and reuse its connection.
        if early:
            raise OverCapacity(f"served connection {limit + 1} during {limit} uploads")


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
        for held in (1, 4, limit - 1):
            for _ in range(3):
                # Teardown still owns a slot after a client observes EOF.
                # Do not carry a previous trial's closing peers into this one.
                with server(cmd + [str(port), *FULL.get(name, [])], port):
                    probe(address, held)
            print(name, held, "idle, 3 complete independent replies before release")
        with server(cmd + [str(port), *FULL.get(name, [])], port):
            capacity(address, limit)
            print(name, "waited for release of one of", limit, "active uploads")
        with server(cmd + [str(port), *FULL.get(name, [])], port):
            idle(port, limit, False)
            print(name, "replaced older idle connections at capacity", limit)
    with TemporaryDirectory() as work:
        for name, cmd in programs(Path(work), args.go_origin, args.nginx).items():
            with server(cmd, PORTS[name]):
                shared(("127.0.0.1", PORTS[name]))
                print(name, "shared updates during idle keep-alive and paused PUT")


if __name__ == "__main__":
    main()
