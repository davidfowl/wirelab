"""Pair the ordinary native collector with two explicit fixed reservations."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from ..current_bursts import report
from ..current_bursts.measure import Timed
from ..long_run.measure import measure
from ..turnover import measure as turnover

HERE = Path(__file__).parent
ORDER = ("baseline", "stage", "stage", "baseline")
SCHEDULE = tuple((kind, label) for kind in ("fixed_rotate", "chunks_rotate") for label in ORDER)


def capture(ordinary, staged, output):
    builds = {"baseline": ordinary, "stage": staged}
    with patch.object(turnover, "Turnover", Timed):
        return measure(builds, SCHEDULE, output)


def replay(folder, *, lean=False):
    with patch.object(report, "SCHEDULE", SCHEDULE):
        return report.check(*report.load(folder), lean=lean)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--builds", nargs=2, type=Path, metavar=("BASELINE", "STAGED"))
    args = parser.parse_args()
    status = capture(*args.builds, args.folder) if args.builds else None
    trials = replay(args.folder, lean=True)
    print(*trials[0])
    for trial in trials:
        print(*trial.values())
    failed = any(t["release_miss"] for t in trials)
    if status is not None and bool(status) != failed:
        raise ValueError("live and replayed verdicts disagree")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
