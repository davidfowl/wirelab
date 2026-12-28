"""Replay ordinary store, EOF and reuse checks on both native binaries."""
from pathlib import Path
import sys
from unittest.mock import patch

from ....budget26.factors.check import PAYLOAD, eof, fields, server, store_check
from .capture import ARMS, artifacts, check, require


def verify(root, *, builds=ARMS[:2]):
    require(__debug__, "enable response checks")
    pins = artifacts(root, builds=builds)
    check(root, builds=builds)
    cases = list(eof.cuts())
    port = eof.baseline.PORT
    for arm in builds:
        binary = root / f"{arm}-ordinary/app/Store"
        store_check(binary)
        with server([binary, str(port), "1024"], port), patch.object(eof, "BODY", PAYLOAD):
            eof.store(port, PAYLOAD)
            for case in cases:
                eof.probe(port, *case)
            print(arm, len(cases), "EOF cases,", fields(port), "field and reuse GETs")
    require(pins == artifacts(root, builds=builds), "changed binaries")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
