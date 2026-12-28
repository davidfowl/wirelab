"""Check the measured membership and chosen subset in Lean."""
import json
from pathlib import Path
import subprocess
import sys

from . import demand


def check(files):
    cases, expected = [], []
    for file, reverse in zip(files, (False, True), strict=True):
        lines = file.read_text().splitlines()
        steps = demand.plan(reverse)
        demand.read(lines, steps)
        for line, (_, width, workers, shape) in zip(lines, steps, strict=True):
            if width == 0:
                continue
            row = json.loads(line)
            owners = row["owners"]
            chosen = "".join(owners[i] for i in row["selected"])
            counts = [s.count(str(i)) for s in (owners, chosen) for i in range(width)]
            cases.append(",".join(map(str, (width, workers, int(shape == "single"), *counts))))
            expected.append(str(workers if shape == "spread" else workers // width))
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      Path(__file__).with_name("Demand.lean"), *cases],
                                     text=True).splitlines()
    demand.require(actual == expected and len(actual) == 90, "eligible workers")
    print("eligible workers checked on", len(actual), "launches")


if __name__ == "__main__":
    check([Path(name) for name in sys.argv[1:]])
