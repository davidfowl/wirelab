"""Check retained capacity independently of observed HTTP response contents."""
from pathlib import Path
import socket
import sys

from comparison.boundary.run import TIMEOUT, read_head, receive
from tests.interop import server
from tests.library.consumers import request
from ...check import require
from .run import MODES, PORT, command

ADDR = "127.0.0.1", PORT
KEY = b"/alpha"
GET = request(b"GET", KEY)
PEEK = request(b"GET", b"/capacity")
MISS = request(b"GET", b"/missing")
HEAD = request(b"HEAD", KEY)
LARGE = bytes(range(256)) * 256


def put(data):
    return request(b"PUT", KEY, f"Content-Length: {len(data)}\r\n".encode()) + data


def capacity(reader):
    fields = read_head(reader, 200)
    n = int(fields["Content-Length"])
    require(0 < n <= 6, "capacity probe body length")
    return int(reader.read(n))


def run(binary, mode):
    with server(command(binary, mode, 1), PORT):
        with socket.create_connection(ADDR, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(put(LARGE))
            receive(reader, 201, b"")
            peer.sendall(GET + GET + PEEK)
            receive(reader, 200, LARGE)
            receive(reader, 200, LARGE)
            inline = capacity(reader)
            peer.sendall(GET)
            receive(reader, 200, LARGE)
        with socket.create_connection(ADDR, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(PEEK)
            resumed = capacity(reader)
            peer.sendall(GET + HEAD + MISS + put(b"new") + GET)
            receive(reader, 200, LARGE)
            fields = read_head(reader, 200)
            require(fields.get_all("Content-Length") == [str(len(LARGE))]
                    and "Transfer-Encoding" not in fields, "HEAD metadata")
            receive(reader, 404, b"")
            receive(reader, 204, b"")
            receive(reader, 200, b"new")
            bigger = LARGE + b"x"
            last = request(b"GET", b"/capacity", b"Connection: close\r\n")
            peer.sendall(put(bigger) + GET + last)
            receive(reader, 204, b"")
            receive(reader, 200, bigger)
            oversized = capacity(reader)
            require(reader.read(1) == b"", "trailing data")
            return inline, resumed, oversized


if __name__ == "__main__":
    require(__debug__, "enable wire assertions")
    for mode in MODES:
        result = run(Path(sys.argv[1]).resolve(), mode)
        print(mode, result, flush=True)
        require(result == (0 if mode == "fresh" else 65536,
                           65536 if mode == "worker" else 0, 0), "capacity")
