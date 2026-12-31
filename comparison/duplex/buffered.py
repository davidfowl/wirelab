"""Observe the public examples' buffered and Expect sequences on loopback."""
import socket

from tests.library.consumers import HELLO, request, response

EXPECTED = {
    "buffered": ["get", "head", "echo", "reused", "missing", "eof"],
    "continue": ["continue", "echo", "reused", "eof"],
}
DATA = b"a\x00\xff\r\n"
CLOSE = b"Connection: close\r\n"


def exchange(port, profile, steps):
    """Record only completed checks, leaving the successful prefix on failure."""
    if not __debug__ or profile not in EXPECTED:
        raise ValueError("enable assertions and select buffered or continue")
    with socket.create_connection(("127.0.0.1", port), timeout=6) as peer, peer.makefile("rb") as reader:
        def check(step, status, data, *, head=False, close=False):
            fields = response(reader, status, data, head=head)
            tokens = {token.strip().lower() for value in fields.get_all("Connection", [])
                      for token in value.split(",")}
            assert ("close" in tokens) == close, fields
            steps.append(step)

        length = b"Content-Length: %d\r\n" % len(DATA)
        if profile == "buffered":
            peer.sendall(request(b"GET", b"/"))
            check("get", 200, HELLO)
            peer.sendall(request(b"HEAD", b"/"))
            check("head", 200, HELLO, head=True)
            peer.sendall(request(b"POST", b"/echo", length) + DATA)
        else:
            peer.sendall(request(b"POST", b"/echo", length + b"Expect: 100-continue\r\n"))
            assert reader.readline().startswith(b"HTTP/1.1 100 ")
            assert reader.readline() == b"\r\n"
            steps.append("continue")
            peer.sendall(DATA)
        check("echo", 200, DATA)
        last = profile == "continue"
        peer.sendall(request(b"GET", b"/", CLOSE if last else b""))
        check("reused", 200, HELLO, close=last)
        if not last:
            peer.sendall(request(b"GET", b"/missing", CLOSE))
            check("missing", 404, b"Not found", close=True)
        assert reader.read(1) == b""
        steps.append("eof")
