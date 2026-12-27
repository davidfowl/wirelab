"""Verify the runtime-async method bodies of the store libraries being profiled."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from ..link import reader, runtime
from .capture import identity
from .report import PINS, check as check_rows, read


def check(work):
    rows = read(work)
    check_rows(rows)
    with TemporaryDirectory(dir=work) as directory:
        inspect = reader(Path(directory))
        for pin in PINS:
            root = work / pin[:8]
            binary = root / "jit/Http11.dll"
            before = identity(root)
            if any(row[key] != value for row in rows if row["pin"] == pin
                   for key, value in before.items()):
                raise ValueError("store differs from capture")
            runtime(binary, inspect, split=False)
            if identity(root) != before:
                raise ValueError("build changed")
            print(pin[:8], before["library"], "Session, RequestLine and Fill use runtime async")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    check(parser.parse_args().work.resolve())
