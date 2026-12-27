"""Check fixture isolation in consumer binaries and on persistent connections."""
import os
from pathlib import Path
import socket
import sys

from tests.direct_checks import CS, BLOOD
from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

GET = (b"/health", b"/authority", b"/status/204", b"/status/205", b"/status/304", b"/handoff")
POST = (b"/stream", b"/trailers")
FIXTURES = {
    "csharp": (CS, 18094),
    "blood": (BLOOD, 18095),
    "rattle": ([os.environ.get("RATTLE_EXE", "src/rattle/bazel-bin/wire")], 18092),
}


def markers(path):
    data = path.read_bytes()
    # Blood retains source locations such as src/blood/handoff.blood:27.
    # Match complete native route literals and paths in HTTP request lines.
    # .NET stores user strings in UTF-16LE and metadata names in UTF-8.
    found = set()
    for route in GET + POST:
        if (route + b"\0" in data or route + b" HTTP/" in data or
                route.decode().encode("utf-16-le") in data):
            found.add(route.decode())
    # Short protocol and trailer names may be assembled into larger values.
    for token in (b"fixture", b"x-trace"):
        if b"\0" + token + b"\0" in data or token.decode().encode("utf-16-le") in data:
            found.add(token.decode())
    for text in ("localhost:1809", "127.0.0.1:1809", "fixture/1", "RequestOnce",
                 "request_once", "Opaque", "FixtureOptions", "FixtureApplication", "wire::client::"):
        if any(text.encode(encoding) in data for encoding in ("ascii", "utf-16-le")):
            found.add(text)
    return found


def check_pipeline(port, *, fixture):
    # RFC 9112 §9.3.2 orders the responses. Only the fixture owns /health.
    # Run the same byte sequences against the application and the fixture.
    payload = b"a\x00b"
    successor = request(b"GET", b"/health", b"Connection: close\r\n")
    for framing, body in (
        (b"Content-Length: 3\r\n", payload),
        (b"Transfer-Encoding: chunked\r\n", b"1\r\na\r\n2\r\n\x00b\r\n0\r\n\r\n"),
    ):
        with socket.create_connection(("127.0.0.1", port), timeout=6) as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"POST", b"/echo", framing) + body + successor)
            first = response(reader, 200, payload)
            assert first.get("Connection", "").lower() != "close"
            status, data = (200, b"ok\n") if fixture else (404, b"Not found")
            last = response(reader, status, data)
            assert last["Connection"].lower() == "close"
            assert reader.read(1) == b""


def check(language):
    command, port = EXAMPLES[language]
    binary = Path(command[1]).with_name("Http11.dll") if language == "csharp" else Path(command[0])
    # A scanner that misses the corresponding standalone build cannot pass.
    expected = {"/health", "fixture/1", "RequestOnce" if language == "csharp" else "request_once"}
    direct, fixture_port = FIXTURES[language]
    missing = expected - markers(Path(direct[1] if language == "csharp" else direct[0]))
    assert not missing, (language, "missing positive controls", missing)
    leaked = markers(binary)
    assert not leaked, (binary, "fixture markers", leaked)

    upgrade = b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n"
    upload = b"Content-Length: 3\r\n"
    with server(direct, fixture_port):
        check_pipeline(fixture_port, fixture=True)
    with server(command + [str(port)], port):
        check_pipeline(port, fixture=False)
        with socket.create_connection(("127.0.0.1", port), timeout=6) as peer, peer.makefile("rb") as reader:
            for route in GET + POST:
                if route in GET:
                    peer.sendall(request(b"GET", route, upgrade if route == b"/handoff" else b""))
                else:
                    peer.sendall(request(b"POST", route, upload) + b"abc")
                fields = response(reader, 404, b"Not found")
                assert fields.get("Connection", "").lower() != "close", route
            peer.sendall(request(b"GET", b"/", b"Connection: close\r\n"))
            assert response(reader, 200, HELLO)["Connection"].lower() == "close"
            assert reader.read(1) == b""
    print(language, "fixed and chunked fixture/application pipelines passed, fixture markers absent,", len(GET + POST), "handler 404s and intact successor")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for response assertions")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
