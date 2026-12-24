"""Time the same tiny response on a synchronously completing transport."""
import argparse
import csv
import io
import os
from pathlib import Path
import subprocess
import sys

from .run import order, verify


def probe(root, blocks, rounds):
    verify(root)
    if (root / "before/AllocationProbe.dll").read_bytes() != (root / "bridge/AllocationProbe.dll").read_bytes():
        raise ValueError("the bridge must run the original handler")
    for trial in range(4 * blocks):
        for position, label in enumerate(order(trial), 1):
            build = "after" if label == "repeat" else label
            result = subprocess.check_output(["dotnet", root / build / "AllocationProbe.dll", str(rounds)],
                                             env=dict(os.environ, DOTNET_TieredCompilation="0"), text=True)
            [row] = csv.DictReader(io.StringIO(result))
            if row["workload"] != "links" or int(row["requests"]) != 64 * rounds or row["writes"] != row["requests"]:
                raise ValueError("expected one write for every short response")
            yield dict(trial=trial+1, position=position, build=label, **row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--blocks", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=1024)
    args = parser.parse_args()
    if min(args.blocks, args.rounds) < 1:
        parser.error("use positive counts")
    writer = None
    for row in probe(args.root.resolve(), args.blocks, args.rounds):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
