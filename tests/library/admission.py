"""Replay the competing decisions and the writing phase in tla/Admission.tla."""
from contextlib import contextmanager
from http.client import parse_headers
import socket

from tests.interop import server
from tests.library.consumers import request, response
from tests.library.handlers import APPS, TIMEOUT

CLOSE = b"Connection: close\r\n"
GRANT = b"Expect: 100-continue\r\n"
FIXED = request(b"POST", b"/ok", b"Content-Length: 2\r\n" + GRANT + CLOSE)
CHUNKS = request(b"POST", b"/ok", b"Transfer-Encoding: chunked\r\n" + GRANT + CLOSE)


@contextmanager
def connection(address):
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        yield peer, reader


def compete(address):
    # Send both heads before observing either result. Keep the winner open
    # until the other request receives its final response. Either can win.
    with connection(address) as fixed, connection(address) as chunks:
        fixed[0].sendall(FIXED)
        chunks[0].sendall(CHUNKS)
        peers = [fixed, chunks]
        statuses = [reader.readline().split(b" ")[1] for _, reader in peers]
        assert sorted(statuses) == [b"100", b"503"], statuses
        winner = statuses.index(b"100")
        peer, reader = peers[winner]
        assert reader.readline() == b"\r\n"
        rejected = peers[1 - winner][1]
        fields = parse_headers(rejected)
        assert fields.get_all("Content-Length") == ["0"] and fields["Connection"].lower() == "close"
        assert rejected.read(1) == b""
        peer.sendall(b"3\r\nabc\r\n0\r\n\r\n" if winner else b"ab")
        response(reader, 200, b"abc" if winner else b"ab")
        assert reader.read(1) == b""


def paused_writer(address):
    with connection(address) as (peer, reader):
        peer.sendall(request(b"POST", b"/hold", b"Content-Length: 3\r\n" + CLOSE) + b"abc")
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        assert parse_headers(reader).get_all("Content-Length") == ["3"]
        assert reader.read(1) == b"a"
        with connection(address) as (other, result):
            other.sendall(FIXED)
            response(result, 503, b"")
            assert result.read(1) == b""
        with connection(address) as (other, result):
            other.sendall(request(b"GET", b"/release", CLOSE))
            response(result, 200, b"")
        assert reader.read() == b"bc"
    with connection(address) as (other, result):
        other.sendall(request(b"POST", b"/ok", b"Content-Length: 3\r\n" + CLOSE) + b"xyz")
        response(result, 200, b"xyz")
        assert result.read(1) == b""


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    for name in ("csharp", "blood", "rattle"):
        command, port = APPS[name]
        with server(command + [str(port)], port):
            for _ in range(32):
                compete(("127.0.0.1", port))
            if name == "csharp":
                paused_writer(("127.0.0.1", port))
                print(name, "held request charge through asynchronous response")
            print(name, "32 overlapping pairs each admitted exactly one request")
