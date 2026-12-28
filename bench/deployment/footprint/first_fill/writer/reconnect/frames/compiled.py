"""Run the unchanged compiled reader checks. A gap in any build exits 1."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from verification.head_reads import line_reader
from ....extract import inspect
from .edit import ARMS


def check(root):
    blocked = False
    for arm in (*ARMS, "scratch"):
        dll = root / arm / "host/Http11.dll"
        try:
            print(arm, "reset", line_reader(dll))
        except ValueError as error:
            print(arm, "BLOCKED line_reader", error)
            blocked = True
        with TemporaryDirectory() as tmp:
            if inspect(dll, Path(tmp)):
                blocked = True
    return int(blocked)


if __name__ == "__main__":
    sys.exit(check(Path(sys.argv[1]).resolve()))
