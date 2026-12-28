"""Replay the ordinary Native AOT hosts with reused sockets and line boundaries."""
from pathlib import Path
import socket
import sys
from unittest.mock import patch

from bench.deployment.footprint.first_fill.checked.native import check as eof
from bench.deployment.footprint.first_fill.writer.growth.run import PAYLOAD
from .run import ARMS, artifacts


def fields(port):
    # TCP can coalesce writes. The separate stream sweep controls read boundaries.
    checked = 0
    for width in (255, 256, 257, 8191, 8192):
        field = b"X:" + b"a" * (width - 2)
        for cut in (1, min(256, width - 1), width):
            with socket.create_connection(("127.0.0.1", port), eof.boundary.TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(eof.GET[:-2] + field[:cut])
                peer.sendall(field[cut:] + b"\r\n\r\n" + eof.GET)
                for _ in range(2):
                    eof.boundary.receive(reader, 200, PAYLOAD)
                peer.sendall(eof.GET)
                eof.boundary.receive(reader, 200, PAYLOAD)
                peer.shutdown(socket.SHUT_WR)
                if reader.read(1):
                    raise ValueError("unexpected suffix")
                checked += 3
    return checked


def check(root):
    if not __debug__:
        raise ValueError("reply checks require assertions")
    before = artifacts(root)
    cases = list(eof.cuts())
    for arm in ARMS[:2]:
        with eof.baseline.host(root / arm, "stock", False), patch.object(eof, "BODY", PAYLOAD):
            eof.store(eof.baseline.PORT, PAYLOAD)
            for case in cases:
                eof.probe(eof.baseline.PORT, *case)
            print(arm, len(cases), "EOF cases,", fields(eof.baseline.PORT), "field and reuse GETs")
    if before != artifacts(root):
        raise ValueError("changed build")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
