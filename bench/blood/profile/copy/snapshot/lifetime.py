"""Check body suppression and progress after a reader leaves a large GET."""
import argparse
from pathlib import Path
import socket

from comparison.boundary.run import TIMEOUT, read_head, receive
from tests.interop import server
from tests.library.consumers import request
from ..run import PATH, PORT, host
from .replacement import GET, PUT, SIZE, begin_get


def check(args):
    address = ("127.0.0.1", PORT)
    old = bytes(range(256)) * (SIZE // 256)
    new = old[::-1]
    conditional = b"If-None-Match: *\r\n"
    with server(host(args, "store", SIZE, 2), PORT):
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(PUT + old)
            receive(reader, 201, b"")
            for method, fields, status in ((b"HEAD", b"", 200), (b"GET", conditional, 304),
                                           (b"HEAD", conditional, 304)):
                peer.sendall(request(method, PATH.encode(), fields) + GET)
                metadata = read_head(reader, status)
                # RFC 9110 §8.6 permits omission or the equivalent GET length.
                assert metadata.get_all("Content-Length", []) in ([], [str(SIZE)])
                assert "Transfer-Encoding" not in metadata
                # The very next bytes must start the pipelined GET reply.
                receive(reader, 200, old)

            begin_get(peer, reader)
            assert reader.read(64) == old[:64]
            # Leave the suffix unread. The server could have finished writing.

        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(PUT + new)
            receive(reader, 204, b"")
            peer.sendall(request(b"GET", PATH.encode(), b"Connection: close\r\n"))
            receive(reader, 200, new)
            assert reader.read(1) == b""
    print("Three bodyless replies preserved their successors. Replacement passed after early close.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    if not __debug__:
        parser.error("run without -O")
    check(parser.parse_args())
