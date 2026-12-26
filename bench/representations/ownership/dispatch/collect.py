"""Check same-thread completion and suspension in balanced process order."""
import csv
from itertools import permutations
import os
from pathlib import Path
import subprocess
import sys


def collect(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "order", "build", "case", "mode", "n", "allocated_bytes"])
    for cycle, builds in enumerate(permutations(("before", "after", "reuse"))):
        for order, name in enumerate(builds):
            output = subprocess.check_output(["dotnet", root / name / "suspended/Example.dll"], text=True,
                                             env=dict(os.environ, DOTNET_TieredCompilation="0"))
            rows = list(csv.reader(output.splitlines()))
            if len(rows) != 13 or rows[0] != ["case", "mode", "n", "allocated_bytes"]:
                raise ValueError("incomplete allocation probe")
            for row in rows[1:]:
                writer.writerow([cycle, order, name, *row])
            sys.stdout.flush()


if __name__ == "__main__":
    collect(Path(sys.argv[1]))
