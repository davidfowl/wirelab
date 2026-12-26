"""Check field cardinality, raw query, echoed bytes, trailers and repeated admission."""
import argparse
from pathlib import Path

from bench.representations.endpoints.check import (
    ADDRESS, CHUNKS, CLOSE, GRANT, ONE, PAIR, PORT, budget, connection, endpoint_checks,
    healthy, reject, request, response, server,
)
from bench.representations.once.run import CHUNKED


def checks():
    for path, fields in [(b"/single", b""), (b"/single", PAIR), (b"/optional", PAIR)]:
        for framing in [ONE, CHUNKS]:
            # The final status must be the first response, without a body or 100.
            reject(request(b"POST", path, fields + framing + GRANT + CLOSE), 400)
    selected = b"x-TrAcE: one\r\n"
    reject(request(b"POST", b"/single", selected + b"Content-Length: 4097\r\n" + GRANT + CLOSE), 413)
    data = bytes(range(256)) * 16
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(request(b"POST", b"/single", selected + b"Content-Length: 4096\r\n" + GRANT))
        assert reader.readline().startswith(b"HTTP/1.1 100 ")
        assert reader.readline() == b"\r\n"
        peer.sendall(data)
        response(reader, 200, data)
        # Absence and an empty line have different cardinality. Commas stay opaque.
        peer.sendall(request(b"POST", b"/optional", ONE) + b"a" +
                     request(b"POST", b"/single", ONE + b"X-Trace:\r\n") + b"b" +
                     request(b"POST", b"/optional", ONE + b"X-Trace: one,two\r\n") + b"c")
        for body in (b"a", b"b", b"c"):
            response(reader, 200, body)
        for query in [b"", b"?", b"?note=%79es", b"?note=yes&note=yes", b"?note=yes"]:
            peer.sendall(request(b"POST", b"/single" + query, selected + CHUNKS + b"Trailer: X-Note\r\n") + CHUNKED)
            fields = response(reader, 200, b"abc")
            assert fields.get_all("X-Observed-Note", []) == (["yes"] if query == b"?note=yes" else [])
        peer.sendall(request(b"POST", b"/optional?note=yes", ONE + b"X-Note: end\r\n" + CLOSE) + b"d")
        assert "X-Observed-Note" not in response(reader, 200, b"d")
        assert reader.read(1) == b""
    healthy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("engines", nargs="+", choices=["csharp", "blood", "rust", "native"])
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for engine in args.engines:
        cmd = ["dotnet", args.root / "csharp/Example.dll"] if engine == "csharp" else [args.root / engine]
        with server([*cmd, str(PORT)], PORT):
            budget(True)
            endpoint_checks()
            checks()
            budget(True)
        print(engine, "passed", flush=True)
