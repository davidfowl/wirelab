"""Record the sender and receiver of one burst without timing the store."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch

from . import relay_marks
from ..gates import require

PIN = "cbae0e065de073034262ef69150dfcc304fd7e7adc51cbc4f1f62167435ac5d5"


def replay(row):
    plain, edges = [], Counter()
    for line in row["marks"]:
        sender, worker, part, seat, parent, budget, attempt, start, end = map(int, line.split())
        if parent == 0:
            require(sender == 4 and worker == part, "donor route")
        else:
            require(0 <= sender < 4 and worker == (sender + 1) % 4, "successor route")
            left, right = row["window"]
            if left <= start and end <= right:
                edges[sender, worker] += 1
        plain.append(" ".join(map(str, (worker, part, seat, parent, budget, attempt, start, end))))
    print("successor visits by edge", sorted(edges.items()))
    with patch.object(relay_marks, "PIN", PIN):
        return relay_marks.replay(dict(row, marks=plain))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        with patch.object(relay_marks, "PIN", PIN):
            relay_marks.capture(args.path, args.capture.resolve())
    row = json.loads(args.path.read_text())
    require("failure" not in row, row.get("failure", "capture"))
    raise SystemExit(replay(row))
