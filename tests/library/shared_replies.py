"""Blood handlers that reply with content they share, which is not copied (#297).

See src/blood/README.md, "Sending stored content"."""
import socket
import sys
from http.client import parse_headers

from tests.interop import server
from tests.library.consumers import request, response

COMMAND, PORT = ["tests/library/blood/checks"], 18107
# Beside the head, past it, and past the socket buffers.
SIZES = 1, 100, 5000, 65536, 5 << 20


def content(size):
    return (bytes(range(251)) * (size // 251 + 1))[:size]


def path(case, size):
    return b"/shared/%s/%d" % (case, size)


def whole(size):
    """HEAD and GET on one connection, then HTTP/1.0. The program ends a connection after two."""
    with socket.create_connection(("127.0.0.1", PORT), 10) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"HEAD", path(b"send", size)) + request(b"GET", path(b"send", size)))
        response(reader, 200, content(size), head=True)
        response(reader, 200, content(size))
        assert reader.read() == b"", "bytes after the reply"
    with socket.create_connection(("127.0.0.1", PORT), 10) as peer, peer.makefile("rb") as reader:
        peer.sendall(b"GET %s HTTP/1.0\r\n\r\n" % path(b"send", size))
        response(reader, 200, content(size))
        assert reader.read() == b"", "bytes after the reply"


def trailers(size):
    with socket.create_connection(("127.0.0.1", PORT), 10) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", path(b"tail", size), b"TE: trailers\r\nConnection: TE\r\n") + request(b"GET", path(b"send", 1)))
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        assert parse_headers(reader)["Transfer-Encoding"] == "chunked"
        assert int(reader.readline(), 16) == size
        assert reader.read(size) == content(size)
        ending = b"\r\n0\r\nX-End: yes\r\n\r\n"
        assert reader.read(len(ending)) == ending
        response(reader, 200, content(1))


def refused(case, size):
    """A handler that replies in two ways at once gets an error, not a mix."""
    with socket.create_connection(("127.0.0.1", PORT), 10) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", path(case, size)))
        fields = response(reader, 500, b"")
        assert fields["Connection"].lower() == "close" and reader.read() == b"", case


def check(command=COMMAND):
    with server(command + [str(PORT)], PORT):
        for size in SIZES:
            whole(size)
            trailers(size)
            for case in (b"body", b"text", b"flow", b"none"):
                refused(case, size)
    print(f"blood: {len(SIZES)} sizes whole, with trailers and refused beside other content", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    check()
