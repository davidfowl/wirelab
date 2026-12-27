"""Connect the two completion orders to Lean and the same native memory run."""
import argparse
import json
import re
import subprocess

from .capture import FIXED, HERE, LARGEST, check, equal
from ..interval.listener import verify


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def projected():
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "Credit.lean", str(FIXED), str(LARGEST)], text=True)
    return list(map(int, output.split()))


def replay(rows, reverse=False, proof=None):
    groups = (("Rattle", 4), ("Rattle", 1), ("Blood", 4), ("C#", 4))
    order = ["fixed", "chunks"]
    if reverse:
        order.reverse()
    plan = [(name, workers, first) for name, workers in groups for first in order]
    pins = {}
    end = 0
    previous = {}
    for row, (name, workers, first) in zip(rows, plan, strict=True):
        equal((row["name"], row["workers"], row["first"]), (name, workers, first), "schedule")
        hashes = row["hashes"]
        if len(hashes) != (2 if name == "C#" else 1) or not all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes):
            raise ValueError("binary identity")
        equal(pins.setdefault(name, hashes), hashes, "changed adapter")
        check(row)
        start, finish = row["client"]
        if start[0] <= end:
            raise ValueError("overlapping trials")
        # Each adapter invocation keeps one reader thread through both
        # orders and (for Rattle) both worker counts. A new one starts at
        # the next language, so only monotonic wall time crosses that cut.
        if name in previous and any(start[j] < previous[name][j] for j in (1, 2)):
            raise ValueError("client counter reversed between trials")
        previous[name] = finish
        end = finish[0]
        if proof is not None:
            offset = 4 if first == "fixed" else 6
            # The second partial fragment repeats the unchanged refusal state.
            equal(row["free"], proof[:4] + [proof[3]] + proof[offset:offset+2], "Lean projection")
    return pins


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    rows = records(HERE / ("review.jsonl" if args.reverse else "first.jsonl"))
    pins = replay(rows, args.reverse, projected())
    print(len(rows), "credit sequences matched")
    folder = HERE / ("current-review" if args.reverse else "current")
    for result in verify(folder, pins["Rattle"][0], args.reverse):
        print(*(f"{k}={result[k]}" for k in ("work", "served", "growth", "cold_miss", "peak",
                                              "ceiling_kib", "over_plan", "cpu_us", "p99_ms")))
