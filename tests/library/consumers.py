"""Exercise standalone consumer builds, independently of the research fixture routes."""
from http.client import parse_headers
import os
import socket
import sys
from tests.interop import server

EXAMPLES = {
    "csharp": (["dotnet", "examples/csharp/bin/Release/net11.0/Example.dll"], 18096),
    "blood": ([os.environ.get("BLOOD_EXAMPLE", "examples/blood/hello")], 18097),
    "rattle": ([os.environ.get("RATTLE_EXAMPLE", "src/rattle/bazel-bin/hello")], 18098),
}
HELLO = b"Hello World!"
DATA = bytes(range(256)) + b"\r\nGET / HTTP/1.1\r\n"


def request(method, target, fields=b""):
    return method + b" " + target + b" HTTP/1.1\r\nHost: example.org\r\n" + fields + b"\r\n"


def response(reader, status, data, head=False):
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 " + str(status).encode() + b" "), line
    fields = parse_headers(reader)
    assert fields.get_all("Content-Length") == [str(len(data))], fields
    assert "Transfer-Encoding" not in fields
    if not head:
        assert reader.read(len(data)) == data
    return fields


def check_external_examples(address):
    # See comparison/VALIDATION.md for the pinned upstream expectations.
    # These example apps serve GET / normally when no protocol is selected.
    with socket.create_connection(address, timeout=6) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", b"/", b"Connection: Upgrade\r\nUpgrade: totally-made-up/1.0\r\n"))
        response(reader, 200, HELLO)
        # Compare exactly the same decoded content in both representations.
        plain = b"Content-Type: text/plain\r\n"
        fixed = request(b"POST", b"/echo", plain + b"Content-Length: 2\r\n") + b"20"
        chunked = request(b"POST", b"/echo", plain + b"Transfer-Encoding: chunked\r\n")
        peer.sendall(fixed + chunked + b"1\r\n2\r\n1\r\n0\r\n0\r\n\r\n" +
                     request(b"GET", b"/", b"Connection: close\r\n"))
        response(reader, 200, b"20")
        response(reader, 200, b"20")
        response(reader, 200, HELLO)
        assert reader.read() == b""


def check_large_body(address):
    # An odd length crosses both I/O block boundaries and common socket
    # buffer sizes. A short send may consume the head and part of the body.
    data = bytes(range(256)) * 32768 + b"end"
    with socket.create_connection(address, timeout=15) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % len(data)))
        peer.sendall(data)
        peer.sendall(request(b"HEAD", b"/") + request(b"GET", b"/", b"Connection: close\r\n"))
        response(reader, 200, data)
        response(reader, 200, HELLO, head=True)
        response(reader, 200, HELLO)
        assert reader.read() == b""


def check(name):
    cmd, port = EXAMPLES[name]
    address = ("127.0.0.1", port)
    with server(cmd + [str(port)], port):
        check_external_examples(address)
        check_large_body(address)
        with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
            s.sendall(request(b"HEAD", b"/?v=1") + request(b"POST", b"/echo",
                b"Expect: 100-continue\r\nTransfer-Encoding: chunked\r\n"))
            response(r, 200, HELLO, head=True)
            assert r.readline().startswith(b"HTTP/1.1 100 ")
            assert r.readline() == b"\r\n"
            s.sendall(b"%x;id=1\r\n" % len(DATA) + DATA + b"\r\n0\r\nX-Note: end\r\n\r\n" +
                      request(b"GET", b"/missing") + request(b"GET", b"/", b"Connection: close\r\n"))
            response(r, 200, DATA)
            response(r, 404, b"Not found")
            assert response(r, 200, HELLO)["Connection"].lower() == "close"
            assert r.read() == b""
        wire = request(b"POST", b"/echo", b"Content-Length: 3\r\n") + b"a\x00b"
        for cut in range(len(wire)+1):
            with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
                s.sendall(wire[:cut])
                s.sendall(wire[cut:] + request(b"GET", b"/", b"Connection: close\r\n"))
                response(r, 200, b"a\x00b")
                response(r, 200, HELLO)
                assert r.read() == b""
        with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
            s.sendall(wire[:-1])
            s.shutdown(socket.SHUT_WR)
            response(r, 400, b"")
            assert r.read() == b""
    print(name, "passed unsupported Upgrade, paired fixed and chunked POSTs, large binary echo, HEAD, Expect, chunked echo, trailers, 404, close, incomplete body and",
          len(wire)+1, "two-write schedules with a successor")


if __name__ == "__main__":
    for language in sys.argv[1:] or EXAMPLES:
        check(language)
