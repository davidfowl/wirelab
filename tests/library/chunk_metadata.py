"""Apply the 1 MiB chunk framing budget to both public request APIs."""
import json
from pathlib import Path
import socket
import subprocess
import sys

from conformance import request_body
from conformance.run import HOST, TIMEOUT, child
from tests.interop import server
from tests.library import boundaries
from tests.library.consumers import EXAMPLES, HELLO, response
from tests.server.metadata_checks import encoded

NAMES = {"csharp": ".NET 11", "blood": "Blood", "rattle": "Native Rattle"}
DELTAS = (-1, 0, 1)
# The streaming adapter confirms 'a' before changing from reading to draining.
FIRST = encoded(8192).removesuffix(b"z\r\n") + b"a"
PAYLOAD = b"a" + b"z" * 127
TRAILER = b"X-Note: end\r\n"


def remainder(delta):
    # RFC 9112 §7.1.1. As in tests/server/metadata_checks.py, the zero
    # chunk costs five bytes. Trailer fields have their own section limit.
    rest = b"\r\n" + encoded(8192) * 126 + encoded(8187 + delta) + b"0\r\n" + TRAILER + b"\r\n"
    assert len(FIRST) + len(rest) - len(PAYLOAD) - len(TRAILER) == (1 << 20) + delta
    return rest


def buffered(port, delta):
    with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(boundaries.HEAD + FIRST + remainder(delta) + boundaries.NEXT)
        if delta > 0:
            fields = response(reader, 400, b"")
            assert fields.get("Connection", "").lower() == "close"
            assert boundaries.MARKER not in fields
        else:
            fields = response(reader, 200, PAYLOAD)
            assert fields.get_all(boundaries.MARKER) == ["yes"]
            assert boundaries.MARKER not in response(reader, 200, HELLO)
        assert reader.read(1) == b""


def streaming(command, delta):
    case = request_body.Case("drain", chunked=True, expect=False)
    with child([*command, case.action], 0, stdout=subprocess.PIPE, bufsize=0) as proc:
        port = int(request_body.event(proc))
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(case.head)
            request_body.expect_event(proc, "head")
            peer.sendall(FIRST)
            request_body.expect_event(proc, "first")
            peer.sendall(remainder(delta) + request_body.NEXT)
            if delta > 0:
                request_body.response(reader, 400, close=True)
            else:
                request_body.expect_event(proc, "complete 1")
                request_body.response(reader, 200)
                request_body.expect_event(proc, "next")
                request_body.response(reader, 204, close=True)
            assert reader.read(1) == b""
        # A rejected drain may neither publish trailers nor dispatch /next.
        events, _ = proc.communicate(timeout=TIMEOUT)
        assert proc.returncode == 0 and not events, (proc.returncode, events)


def check(language, command):
    example, port = EXAMPLES[language]
    with server([*example, str(port)], port):
        for delta in DELTAS:
            buffered(port, delta)
    for delta in DELTAS:
        streaming(command, delta)
    print(language, "passed buffered and streaming chunk metadata at limit - 1, limit and limit + 1")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    manifest = json.loads(Path("conformance/project.json").read_text())
    commands = {c["name"]: c["requestBody"] for c in manifest["candidates"] if "requestBody" in c}
    for name in sys.argv[1:] or NAMES:
        check(name, commands[NAMES[name]])
