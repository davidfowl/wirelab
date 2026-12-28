"""Replay the timed executables and their managed first-read comparison."""
import json
from pathlib import Path
import sys

from ..checked import bridge
from ..checked.native import check
from ..run import BUILDS, artifacts


def replay(out):
    if not __debug__:
        raise ValueError("enable response assertions")
    pins = artifacts(out, nginx=True)
    for log in ("probe.jsonl", "trials.jsonl"):
        with (out / log).open() as stream:
            if json.loads(next(stream)) != pins:
                raise ValueError(f"files differ from {log}")

    cases = list(check.cuts())
    for name in BUILDS:
        port = check.baseline.PORT
        with check.baseline.host(out / name, "stock", False):
            check.store(port, check.BODY)
            for case in cases:
                check.probe(port, *case)
        print(name, len(cases), "EOF cases passed", flush=True)
    bridge.main(*(out / name / "jit/Http11.dll" for name in BUILDS))
    if artifacts(out, nginx=True) != pins:
        raise ValueError("changed artifacts")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
