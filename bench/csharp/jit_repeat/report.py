"""Keep native diagnostic counts outside the CPU comparison."""
from pathlib import Path
import json
import subprocess
import sys

from bench.csharp.early_tier.report import compare, validate
from bench.csharp.session_tier.report import report
from .check import controls
from .records import WATCH

HERE = Path(__file__).resolve().parent


def replay(root):
    rows = list(map(json.loads, (root / "trials.jsonl").read_text().splitlines()))
    ids = validate(rows)
    session = json.loads((root / "0/launch.json").read_text())["ids"]
    for i, (positions, count, events) in enumerate(controls(root, ids, session)):
        print(i, "visible", positions, "total", count)
        for method, records in events.items():
            print(method.split("(")[0], records)
        extra = events[WATCH][1:]
        print("extra Watch bytes and diagnostic cycles", sum(e[2] for e in extra), sum(e[3] for e in extra))
    return rows


def spread(rows):
    pairs = [pair for pair, _, _ in compare(rows)]
    args = [f"{x},{y}" for x, y in pairs]
    check = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Spread.lean", *args],
                                    text=True, timeout=90)
    if check.splitlines() != [str(max(p) >= 2 * min(p)).lower() for p in pairs]:
        raise ValueError("spread disagreement")
    print("First, later, lifetime impossible even with zero candidate CPU", *check.splitlines())


if __name__ == "__main__":
    rows = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    report(rows)
    spread(rows)
