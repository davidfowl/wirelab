"""Replay the actual estimate updates and every tagged offer on the same visits."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from . import look_capture, look_turn, service, vacancy_gate
from ..gates import require

PINS = dict(plain=vacancy_gate.CONFIRM_COST,
            marked="dbf079ac493fe840d4d17434ab85831a0073068f62928bbc10d56aab35c90765")
STORE = "e26f437ed1eaf37feddc28ac66ef2c501a48f155884b3f6d683182ff9db41854"


def updates(row):
    projection, values, results = [], [], []
    clipped = earlier = 0
    for line in row["marks"]:
        if not line.startswith("visit "):
            projection.append(line)
            continue
        columns = line.split()
        require(len(columns) == 17, "cost fields")
        number, count = map(int, columns[7:9])
        before, spent, updated = map(int, columns[14:])
        require(count <= 1 and 0 <= before <= 400007 and 0 <= spent < 2**64, "sample")
        average = before - before // 8 + min(spent, 400000) // 8
        if updated != average:
            clipped += 1
            earlier += int(count == 1 and 1 <= number <= 39)
        values.append(f"{before},{spent}")
        results.append(updated)
        projection.append(" ".join(columns[:14]))
    require(len(results) >= 329, "cost coverage")
    lean = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                    Path(__file__).with_name("ConfirmCost.lean"), *values],
                                   timeout=60, text=True)
    require(list(map(int, lean.splitlines())) == results, "cost update")
    return dict(row, marks=projection), (len(results), clipped, earlier)


def replay(path, reverse=False):
    original = look_turn.analyze

    def checked(row, pending):
        projected, counts = updates(row)
        print("updates, clipped, clipped on 1-39", *counts)
        return original(projected, pending)

    with patch.object(look_capture, "PINS", PINS), patch.object(look_turn, "analyze", checked):
        return look_turn.replay(path, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        with patch.multiple(service, MARKED=PINS["marked"], PINS=PINS):
            service.capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
