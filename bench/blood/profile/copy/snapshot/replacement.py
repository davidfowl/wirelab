"""A replacement must leave partially consumed GETs intact on their original sockets."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import socket

from comparison.boundary.run import TIMEOUT, read_head, receive
from tests.interop import server
from tests.library.consumers import request
from ..run import PATH, PORT, host, store

SIZE = 1 << 20
GET = request(b"GET", PATH.encode())
PUT = request(b"PUT", PATH.encode(), f"Content-Length: {SIZE}\r\n".encode())


def begin_get(peer, reader):
    peer.sendall(GET)
    fields = read_head(reader, 200)
    assert fields.get_all("Content-Length") == [str(SIZE)]
    assert "Transfer-Encoding" not in fields


def check(args):
    old = bytes(range(256)) * (SIZE // 256)
    with server(host(args, "store", SIZE, 3), PORT), ExitStack() as stack:
        store(PORT, old)

        def connect():
            peer = stack.enter_context(socket.socket())
            peer.settimeout(TIMEOUT)
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
            peer.connect(("127.0.0.1", PORT))
            return peer, stack.enter_context(peer.makefile("rb"))

        writer, ack = connect()
        readers = [connect(), connect()]
        for shift in (1, 2):
            new = old[shift:] + old[:shift]
            for peer, reader in readers:
                begin_get(peer, reader)
                assert reader.read(64) == old[:64]

            # Only client consumption is ordered. The server may already
            # have handed all the old bytes to the kernel.
            writer.sendall(PUT + new)
            receive(ack, 204, b"")
            for peer, reader in readers:
                assert reader.read(SIZE - 64) == old[64:]
                begin_get(peer, reader)
                assert reader.read(SIZE) == new, "stale GET after replacement"
            old = new
    print("Two replacements preserved four old replies and four fresh GETs on the same sockets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    if not __debug__:
        parser.error("run without -O")
    check(parser.parse_args())
