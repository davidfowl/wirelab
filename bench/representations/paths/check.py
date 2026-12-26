"""Require the same application decisions across alternating paths in one pipeline."""
import argparse
from pathlib import Path
import socket

from bench.representations.once.run import HELLO, PORT, request, server
from tests.library.consumers import response


def check(root, engine):
    cmd = ["dotnet", root / "csharp/Example.dll"] if engine == "csharp" else [root / engine]
    pair = b"X-Trace: one\r\nx-trace: two\r\n"
    body = b"Content-Length: 3\r\n"
    packets = [
        request(b"GET", b"/", pair),
        request(b"POST", b"/echo?q", body + pair) + b"abc",
        request(b"GET", b"/?echo", pair * 2),
        request(b"POST", b"/echo", body + pair.replace(b"one", b"two")) + b"abc",
        request(b"POST", b"/echo", body + pair + b"Connection: close\r\n") + b"xyz",
    ]
    with server([*cmd, str(PORT)], PORT):
        with socket.create_connection(("127.0.0.1", PORT), 6) as peer, peer.makefile("rb") as reader:
            peer.sendall(b"".join(packets))
            for status, data in [(200, HELLO), (200, b"abc"), (200, HELLO), (400, b""), (200, b"xyz")]:
                response(reader, status, data)
            assert reader.read() == b""
    print(root.name, engine, "passed five pipelined requests")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("engines", nargs="+", choices=["csharp", "blood", "rust", "native"])
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for version in ("before", "after"):
        for language in args.engines:
            check(args.builds / version, language)
