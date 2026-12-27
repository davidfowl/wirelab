"""Verify replacement and connection reuse outside the diagnostic and timed runs."""
import socket
import sys
import time
from pathlib import Path

from comparison.boundary import run as boundary
from ..run import launch
from .compare import builds


def suffix(port):
    get = b"GET /control/links HTTP/1.1\r\nHost: localhost\r\n\r\n"
    with socket.create_connection(("127.0.0.1", port), 5) as peer, peer.makefile("rb") as reader:
        # Force a gap before any input and between replies. An empty read
        # signals readiness only. A positive-size read still decides EOF.
        time.sleep(.05)
        peer.sendall(get)
        boundary.receive(reader, 200, b"abc")
        time.sleep(.05)
        peer.sendall(get + get[:1])
        boundary.receive(reader, 200, b"abc")
        time.sleep(.05)
        peer.sendall(get[1:] + get)
        peer.shutdown(socket.SHUT_WR)
        for _ in range(2):
            boundary.receive(reader, 200, b"abc")
        if reader.read(1):
            raise RuntimeError("expected EOF")


def run(folder):
    sequences = boundary.histories()
    for name in builds(folder):
        with launch(folder / name, "shared") as (_, port, _):
            suffix(port)
            boundary.check_pipeline("C#", port)
            boundary.check_replacement("C#", port)
            boundary.check_lengths("C#", port)
            for rows in sequences:
                boundary.check_history(port, rows)
        print(name, "passed suffix, pipeline, replacement, length and 16 Lean histories")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("response checks require assertions")
    run(Path(sys.argv[1]))
