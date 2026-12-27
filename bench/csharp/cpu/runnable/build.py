"""Repeat the timed section of the checked client on the same 1,000 sockets."""
from pathlib import Path
import subprocess
import sys

WINDOWS = 3


def repeat(source):
    first = "dials.Store(0)"
    last = "    // Each peer appears once."
    if source.count(first) != 1 or source.count(last) != 1:
        raise ValueError("review client measurement boundaries")
    # After each window the client already stops for a line. Reuse that
    # barrier for the next window or, finally, the original socket audit.
    return source.replace(first, f"for range {WINDOWS} {{\n\t{first}").replace(last, "}\n" + last)


def build(work):
    path = work / "windows.go"
    path.write_text(repeat((work / "load.go").read_text()))
    subprocess.run(["go", "build", "-o", work / "windows", path], check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
