"""Attribute absent watches in the same staged first-pop diagnostic."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch

from . import receipts, relay_marks
from ..gates import require

PRIOR = "59ef94ff167e186f570e5a7ee09335f148122617040948081d851f0b8c0a3984"
CURRENT = "3ba1d928d8b36986c36fe8769eed4a3611aeb979a67fbece5ed2e23b48be7a6b"


def replay(row, prior):
    require("failure" not in row, row.get("failure", "capture"))
    transfers = Counter()
    marks = []
    for line in row["marks"]:
        fields = line.split()
        if fields[0] == "pop":
            _, _, _, _, taken, left = map(int, fields[1:])
            if not taken and left:
                require(129 <= left <= 133 + 128, "transfer")
                if left < 133:
                    label = ["unknown", "other", "guard-current", "guard-stale"][left - 129]
                else:
                    label = f"donor with {left - 133} ready"
                transfers[label] += 1
                # Project absence back to the original receipt format.
                fields[-1] = "129"
        marks.append(" ".join(fields))
    print("last transfer at first miss", sorted(transfers.items()))
    require(prior or not transfers["guard-stale"], "stale take")
    with patch.object(receipts, "PIN", PRIOR if prior else CURRENT):
        return receipts.replay(dict(row, marks=marks))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--prior", action="store_true")
    args = parser.parse_args()
    if args.capture:
        with patch.object(relay_marks, "PIN", PRIOR if args.prior else CURRENT):
            relay_marks.capture(args.path, args.capture.resolve())
    raise SystemExit(replay(json.loads(args.path.read_text()), args.prior))
