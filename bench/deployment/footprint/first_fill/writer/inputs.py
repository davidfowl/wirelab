"""Require the same checked library for the managed and native builds."""
from pathlib import Path
import sys

from ..checked.native.build import compiler_input, verify


def check(tree, arm):
    library = compiler_input(tree)
    if library.read_bytes() != (arm / "jit/Http11.dll").read_bytes():
        raise ValueError("different managed inputs")
    binary = tree / "ordinary/Store"
    if binary.read_bytes() != (arm / "Store").read_bytes():
        raise ValueError("different executable")
    print(arm.name, "matched managed input, native build ID", verify(binary, False))


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
