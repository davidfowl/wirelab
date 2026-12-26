"""Run ordinary checked requests through the pinned nginx kit adapter on loopback."""
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory

from comparison.boundary.sections import read_fields, values
from tests.interop import server

ADAPTER = Path(__file__).resolve().parents[4] / "comparison/kit/nginx/adapter.sh"
PORT = 19688


def check(binary):
    cases = [(b"GET /", b"", b"", b"Hello World!")]
    for zeros in (0, 7, 1024):
        cases.append((b"POST /echo", b"Content-Length: " + b"0" * zeros + b"3\r\n", b"abc", b"abc"))
    cases.append((b"POST /echo", b"Transfer-Encoding: chunked\r\n", b"3\r\nabc\r\n0\r\n\r\n", b"abc"))
    with TemporaryDirectory() as tmp, server(["sh", ADAPTER, binary, tmp, str(PORT)], PORT):
        for _ in range(16):
            with socket.create_connection(("127.0.0.1", PORT), 5) as peer, peer.makefile("rb") as reader:
                for i, (target, fields, body, expected) in enumerate(cases):
                    close = b"Connection: close\r\n" if i == len(cases) - 1 else b""
                    peer.sendall(target + b" HTTP/1.1\r\nHost: localhost\r\n" + fields + close + b"\r\n" + body)
                    status = reader.readline()
                    headers, _ = read_fields(reader)
                    if not status.startswith(b"HTTP/1.1 200 ") or b"transfer-encoding" in headers:
                        raise ValueError(status)
                    if values(headers, b"content-length") != [str(len(expected)).encode()]:
                        raise ValueError("length")
                    if reader.read(len(expected)) != expected:
                        raise ValueError("body")
                if reader.read(1):
                    raise ValueError("expected EOF")
    print("16 connections, 80 checked replies including padded, fixed and chunked echoes")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
