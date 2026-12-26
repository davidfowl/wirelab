"""Reuse the checked endpoint exchange for required, optional and repeated requests."""
import sys
from pathlib import Path

from bench.representations.specialize import alloc
from bench.representations.specialize.run import run, workload


def configure():
    workload()
    for name, path, fields in [
        ("absent", b"/optional", b""),
        ("one", b"/single", b"X-Trace: abcdefghijklmnop\r\n"),
        ("large", b"/single", b"X-Trace: " + b"x" * 4096 + b"\r\n"),
    ]:
        run.FIXED_PATHS[name] = path
        run.CASES[name] = fields + b"Content-Length: 3\r\n"


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    configure()
    if len(sys.argv) == 3 and sys.argv[1] == "--alloc":
        alloc.count(Path(sys.argv[2]))
    else:
        run.main()
