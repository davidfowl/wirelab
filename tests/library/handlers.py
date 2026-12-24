"""Exercise the response writer through deliberately incorrect test applications."""
import os
import socket
import sys

from tests.interop import server
from tests.library.consumers import request, response

APPS = {
    "csharp": (["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"], 18106),
    "blood": ([os.environ.get("BLOOD_CHECKS")], 18107),
    "rust": ([os.environ.get("RUST_CHECKS")], 18108),
}


def check(language):
    command, port = APPS[language]
    address = ("127.0.0.1", port)
    errors = [b"/length", b"/coding", b"/newline", b"/101", b"/204", b"/205", b"/304", b"/600"]
    if language == "csharp":
        errors.append(b"/throw")
    with server(command + [str(port)], port):
        for path in errors:
            with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
                s.sendall(request(b"GET", path))
                fields = response(r, 500, b"")
                assert "X-Test" not in fields and fields["Connection"].lower() == "close", path
                assert r.read() == b"", path
        with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
            s.sendall(request(b"POST", b"/ok", b"Content-Length: 4\r\nExpect: 100-continue\r\n"))
            response(r, 413, b"")
            assert r.read() == b""
        with socket.create_connection(address, timeout=6) as s, s.makefile("rb") as r:
            s.sendall(request(b"GET", b"/reset") +
                      request(b"POST", b"/ok", b"Content-Length: 3\r\n") + b"abc")
            response(r, 205, b"")
            fields = response(r, 200, b"abc")
            assert fields["X-Test"] == "yes" and fields["Connection"].lower() == "close"
            assert r.read() == b""
    print(language, "passed", len(errors), "invalid responses, body limit, 205 framing and request quota")


if __name__ == "__main__":
    for name in sys.argv[1:] or APPS:
        check(name)
