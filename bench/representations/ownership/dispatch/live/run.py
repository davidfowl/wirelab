"""Collect isolated heap and event samples for the three safe C# builds."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys

CASES = ("empty", "fixed3", "fixed4096", "fixed8140", "split3", "chunked3", "retained4096")
BUILDS = ("before", "direct", "control", "reuse")
SIZES = (256, 2048)
PHASES = ("ready", "held", "released")
KEY = ("case", "n", "round", "position", "build")
HEAP = KEY + ("phase", "index", "managed", "heap", "fragmented", "committed")
POOL = KEY + ("rents", "rented", "held", "repeated_ids")


def schedule(mode):
    if mode == "pool":
        for case in CASES:
            for n in SIZES:
                for i, name in enumerate(("before", "direct", "reuse")):
                    yield case, n, 0, i, name
        return
    for rnd, order in enumerate(("0132", "1203", "2310", "3021")):
        for case in CASES:
            for n in ((0, *SIZES) if case == "empty" else SIZES):
                for pos, idx in enumerate(order):
                    yield case, n, rnd, pos, BUILDS[int(idx)]


def run(root, mode):
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="2", DOTNET_TieredCompilation="0")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEAP if mode == "heap" else POOL)
    for key in schedule(mode):
        case, n, _, _, label = key
        name = "before" if label == "control" else label
        result = subprocess.check_output(
            ["dotnet", root / name / "Example.dll", case, str(n), mode],
            env=env, text=True, timeout=60)
        lines = list(csv.reader(result.splitlines()))
        if len(lines) != (3 if mode == "heap" else 1):
            raise ValueError((key, result))
        for line in lines:
            writer.writerow([*key, *line])
        sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=("heap", "pool"))
    args = parser.parse_args()
    run(args.root.resolve(), args.mode)
