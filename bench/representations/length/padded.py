"""Keep the same three-byte echo and change only the decimal spelling."""
import sys
from pathlib import Path

from bench.representations.specialize import alloc
from bench.representations.specialize.run import run, workload


def padded():
    workload()
    original = b"Content-Length: 3\r\n"
    if run.CASES["fixed"].count(original) != 1:
        raise ValueError("expected one three-byte fixed echo")
    run.CASES["fixed"] = run.CASES["fixed"].replace(
        original, b"Content-Length: " + b"0" * 1023 + b"3\r\n")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    padded()
    if len(sys.argv) == 3 and sys.argv[1] == "--alloc":
        alloc.workload = padded
        alloc.count(Path(sys.argv[2]))
    else:
        run.main()
