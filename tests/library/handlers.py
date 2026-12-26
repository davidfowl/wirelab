"""Exercise the response writer through deliberately incorrect test applications."""
from http.client import parse_headers
import os
import socket
import sys

from tests.interop import server
from tests.library.consumers import request, response

TIMEOUT = 6
APPS = {
    "csharp": (["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"], 18106),
    "blood": ([os.environ.get("BLOOD_CHECKS", "tests/library/blood/checks")], 18107),
    "rattle": (["src/rattle/bazel-bin/handler_checks"], 18108),
    "rust": ([os.environ.get("RUST_CHECKS")], 18108),
}


def check_plans(address):
    # A successful first response must end immediately before the next
    # status line. The second response has a body even after a HEAD.
    successor = request(b"POST", b"/ok", b"Content-Length: 3\r\n") + b"xyz"
    accepted = refused = 0
    for method in (b"GET", b"HEAD"):
        for size in (0, 3):
            for code in range(100, 601):
                path = (b"/empty/" if size == 0 else b"/") + str(code).encode()
                try:
                    with socket.create_connection(address, timeout=TIMEOUT) as peer, peer.makefile("rb") as reader:
                        peer.sendall(request(method, path) + successor)
                        # A 426 needs a protocol to name, and this listener has none
                        # (tests/library/upgrade_required.py).
                        if code < 200 or code > 599 or code == 426 or (size and code in (204, 205, 304)):
                            fields = response(reader, 500, b"")
                            assert "X-Test" not in fields and fields["Connection"].lower() == "close"
                            refused += 1
                        else:
                            line = reader.readline()
                            assert line.startswith(b"HTTP/1.1 %d " % code) and line.endswith(b"\r\n"), line
                            fields = parse_headers(reader)
                            assert fields.get_all("X-Test") == ["planned"], fields
                            assert "Transfer-Encoding" not in fields
                            length = [] if code in (204, 304) else [str(size)]
                            assert fields.get_all("Content-Length", []) == length, fields
                            if method == b"GET" and size:
                                assert reader.read(size) == b"abc"
                            final = response(reader, 200, b"xyz")
                            assert final["Connection"].lower() == "close"
                            accepted += 1
                        assert reader.read(1) == b""
                except Exception as error:
                    raise RuntimeError((address, method, code, size)) from error
    print(address[1], accepted, "exact successors and", refused, "rejections before commitment", flush=True)


def check(language):
    command, port = APPS[language]
    address = ("127.0.0.1", port)
    errors = [b"/length", b"/coding", b"/newline", b"/101", b"/204", b"/205", b"/304", b"/426", b"/600"]
    if language == "csharp":
        errors.append(b"/throw")
    with server(command + [str(port)], port):
        check_plans(address)
        for path in errors:
            with socket.create_connection(address, timeout=TIMEOUT) as s, s.makefile("rb") as r:
                s.sendall(request(b"GET", path))
                fields = response(r, 500, b"")
                assert "X-Test" not in fields and fields["Connection"].lower() == "close", path
                assert r.read() == b"", path
        with socket.create_connection(address, timeout=TIMEOUT) as s, s.makefile("rb") as r:
            s.sendall(request(b"POST", b"/ok", b"Content-Length: 4\r\nExpect: 100-continue\r\n"))
            response(r, 413, b"")
            assert r.read() == b""
        with socket.create_connection(address, timeout=TIMEOUT) as s, s.makefile("rb") as r:
            s.sendall(request(b"GET", b"/reset") +
                      request(b"POST", b"/ok", b"Content-Length: 3\r\n") + b"abc")
            response(r, 205, b"")
            fields = response(r, 200, b"abc")
            assert fields["X-Test"] == "yes" and fields["Connection"].lower() == "close"
            assert r.read() == b""
    print(language, "passed", len(errors), "invalid responses, body limit, 205 framing and request quota")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for response assertions")
    for name in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(name)
