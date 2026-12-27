"""Run the folded IL checks and the loopback checks on the matched pair."""
from pathlib import Path
import socket
import sys

from bench.scale.run import PATH, store
from comparison.boundary import run as boundary
from .. import bridge
from ... import native
from ...run import BUILDS, baseline
from . import pins

# Match bench/scale/active/main.go and the body installed by baseline.measure.
GET = f"GET {PATH} HTTP/1.1\r\nHost: 127.0.0.1:{baseline.PORT}\r\n\r\n".encode("ascii")
BODY = bytes(range(3))


def cuts():
    # Same cut rule as evidence/check-head-eof.py, with the timed Store route.
    for prior in range(3):
        for ignored in (b"", b"\r\n"):
            data = ignored + GET
            # Both variants have the same empty prefix. Run it once per history.
            for cut in range(1 if ignored else 0, len(data) + 1):
                status = None if cut in (0, len(ignored)) else 200 if cut == len(data) else 400
                yield prior, data[:cut], status, False
                if prior:
                    yield prior, data[:cut], status, True


def probe(port, prior, prefix, status, wait):
    with socket.create_connection(("127.0.0.1", port), boundary.TIMEOUT) as peer, peer.makefile("rb") as reader:
        if wait:
            peer.sendall(GET * prior)
            for _ in range(prior):
                boundary.receive(reader, 200, BODY)
        peer.sendall(prefix if wait else GET * prior + prefix)
        peer.shutdown(socket.SHUT_WR)
        if not wait:
            for _ in range(prior):
                boundary.receive(reader, 200, BODY)
        if status == 200:
            boundary.receive(reader, 200, BODY)
        elif status == 400:
            fields = boundary.read_head(reader, 400)
            assert fields.get_all("Connection") == ["close"]
            assert fields.get_all("Content-Length") == ["0"]
            assert "Transfer-Encoding" not in fields
        assert reader.read(1) == b"", (prior, prefix, status, wait)


def replay(out):
    if not __debug__:
        raise RuntimeError("enable assertions for response checks")
    pins.check(out)
    bridge.main(out / "stock/Http11.dll", out / "inline/Http11.dll")
    pins.check(out)
    native.check(out)
    cases = list(cuts())
    for name in BUILDS:
        with baseline.host(out / name, "stock", False):
            store(baseline.PORT, BODY)
            for case in cases:
                probe(baseline.PORT, *case)
        print(name, len(cases), "fresh, pipelined and sequential EOF cases passed")
    pins.check(out)


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
