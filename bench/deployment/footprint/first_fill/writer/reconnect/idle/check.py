"""Exercise each ordinary executable, then run the existing managed-link diagnostics."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ....checked.native import check as eof
from ....extract import inspect
from ...growth.run import PAYLOAD
from .run import ARMS, artifacts


def check(root):
    if not __debug__:
        raise ValueError("require assertions")
    before = artifacts(root)
    cases = list(eof.cuts())
    for arm in ARMS[:2]:
        with eof.baseline.host(root / arm, "stock", False), patch.object(eof, "BODY", PAYLOAD):
            eof.store(eof.baseline.PORT, PAYLOAD)
            for case in cases:
                eof.probe(eof.baseline.PORT, *case)
        print(arm, len(cases), "loopback EOF cases passed", flush=True)
    if artifacts(root) != before:
        raise ValueError("artifacts changed")
    for arm in ARMS[:2]:
        with TemporaryDirectory() as temp:
            gaps = inspect(root / arm / "jit/Http11.dll", Path(temp))
            if gaps:
                raise SystemExit(f"{arm}: compiled proof links incomplete")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
