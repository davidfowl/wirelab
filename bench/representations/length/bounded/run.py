"""Compare a complete buffered head and a checked end-to-end exchange separately."""
import argparse
import csv
from functools import partial
from pathlib import Path
import sys

from bench.representations.borrowing import codegen, run as sockets
from . import heads
from .build import BUILDS

CASES = ("fixed", "small", "padded", "echo", "mixed")
ROUNDS = {"serial": 64, "repeat": 192}


def compare(root, mode, core):
    sockets.fields()
    run = sockets.run
    run.CASES["padded"] = run.CASES["fixed"].replace(b"Length: 3", b"Length: " + b"0" * 1023 + b"3")
    assert len(run.CASES["padded"]) == len(run.CASES["fixed"]) + 1023
    run.FIXED_PATHS["padded"] = run.FIXED_PATHS["fixed"]
    if core is not None:
        run.server = partial(sockets.pinned, run.server, core)
    sockets.CASES["length"] = CASES
    sockets.compare(root, "length", ROUNDS[mode], 8, builds=BUILDS)


def sizes(root):
    names = ["read_fields", "bounded_line", "parse_field"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["build", "text", *names, "calls_bounded_line", "calls_parse_field"])
    for trial in BUILDS[:-1]:
        writer.writerow([trial, *codegen.measure(root / trial / "blood", names=names)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["heads", "codegen", *ROUNDS])
    parser.add_argument("--server-cpu", type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.mode == "heads":
        heads.measure(args.root)
    elif args.mode == "codegen":
        sizes(args.root)
    else:
        compare(args.root, args.mode, args.server_cpu)
