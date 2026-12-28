"""Run the bounded comparison against exactly the preceding fixed-stage guard."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..report import require
from ..stage_owners.guard import trial
from . import edges

HERE = Path(__file__).parent
PINS = {"guard": trial.GUARD, "chunk": "c60f83eba4d0aa48b4150ddcd8727a370f2728d2d0aa5ce71572b4b335f1ced5"}
ARMS = tuple(PINS)


def capacities(path):
    rows = edges.checked(path)
    args = [f"{kind},{n},{cap}" for kind, n, _, _, _, cap in rows]
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Stage.lean",
                                   *args], text=True)
    failures = edges.violations(rows)
    require(set(out.splitlines()) <= {"true", "false"} and len(out.splitlines()) == len(rows),
            "missing Lean readings")
    expected = [(r[0], r[1], r[2]) for r, flag in zip(rows, out.splitlines(), strict=True)
                if flag == "true"]
    require(expected == [(k, n, cut) for arm, k, n, cut, *_ in failures if arm == "chunk"],
            "capacity disagreement")
    print(len(rows), "pairs,", len(failures), "capacity misses")
    return int(bool(failures))


def compare(folder, builds=None, *, short=False, reverse=False, pins=PINS):
    if builds:
        builds = {k: builds.resolve() / k for k in ARMS}
    with patch.object(trial, "ARMS", ARMS), patch.object(trial, "ORDER", ARMS + ARMS[::-1]):
        if short:
            return trial.short(folder, builds, pins)
        return trial.bursts(folder, builds, pins, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--builds", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--short", action="store_true")
    mode.add_argument("--reverse", action="store_true")
    mode.add_argument("--capacities", action="store_true")
    args = parser.parse_args()
    if args.capacities:
        require(args.builds is None, "capture sizes with edges first")
        raise SystemExit(capacities(args.folder))
    raise SystemExit(compare(args.folder, args.builds, short=args.short, reverse=args.reverse))
