"""Replay the original checks before comparing simultaneous ownership."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..current_bursts import report
from ..long_run import replay
from ..report import require
from ..resident.measure import WAVES
from .measure import FIELDS, PERIODS, PLAN, WORK

HERE = Path(__file__).parent
RECORDED = {
    "stage": "8e8b6b82066473211c725894e48992fd64968ac0c0343d54b475aec90256db08",
    "owners": "33dc56b8035a49ca50302719dbfd9b92bbcd44d07b2456fe6ac924fd46655009",
}


def interval(rows):
    for row in rows:
        require(row["live"] == 0 and row["promotions"] == row["drops"] == 8,
                "unbalanced final reservations")
        require(1 <= row["low_high"] <= row["high"] <= 8, "invalid overlap interval")
    return max(r["low_high"] for r in rows), max(r["high"] for r in rows)


def compare(first, later):
    if later[1] <= first[0]:
        return "no increase"
    if first[1] < later[0]:
        return "increase"
    return "unknown"


def review(attempts, samples, waves, *, reverse=False, lean=False, expected=RECORDED):
    builds = ("owners", "stage") if reverse else ("stage", "owners")
    schedule = tuple((WORK, name) for name in builds)
    with patch.object(report, "SCHEDULE", schedule), patch.object(replay, "PLAN", PLAN):
        trials = report.check(attempts, samples, waves)
    for attempt in attempts:
        require(attempt["sha256"] == expected[attempt["build"]], "wrong executable")
    for row in [*waves, *samples]:
        require(row["map_ns"] > 0 and 0 < row["ordinary_anon"] <= row["ordinary_rss"]
                <= row["ordinary_kib"] and row["all_anon"] >= row["ordinary_anon"], "mapping totals")
    for n, trial in enumerate(trials):
        periods = samples[n * PERIODS:(n + 1) * PERIODS]
        groups = [waves[i * WAVES:(i + 1) * WAVES] for i in range(n * PERIODS, (n + 1) * PERIODS)]
        plain = builds[n] == "stage"
        if plain:
            require(all(w[f] == -1 for group in groups for w in group for f in FIELDS),
                    "ordinary executable reported counters")
        bounds = [] if plain else [interval(group) for group in groups]
        trial.update(bounds=bounds, quiet_sequence=[r["quiet_kib"] for r in periods],
                     ordinary_sequence=[r["ordinary_rss"] for r in periods])
        if bounds:
            trial["second_vs_first"] = compare(bounds[0], bounds[1])
        if lean:
            # The zero pair is only a placeholder for the unmarked build.
            first, second = bounds[:2] if bounds else [(0, 0)] * 2
            values = [*trial["quiet_sequence"], *first, *second]
            out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Bounds.lean",
                                           ",".join(map(str, values))], text=True)
            require(out.strip() == f"{str(bool(trial['cold_miss'])).lower()} {compare(first, second)}",
                    "Lean disagrees")
    return trials


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--hashes", nargs=2, metavar=("STAGE", "OWNERS"),
                        help="expected SHA-256 for a fresh pair, always plain first")
    args = parser.parse_args()
    expected = dict(zip(("stage", "owners"), args.hashes)) if args.hashes else RECORDED
    results = review(*report.load(args.folder), reverse=args.reverse, lean=True, expected=expected)
    for trial in results:
        print(trial)
    raise SystemExit(int(any(t["release_miss"] for t in results)))
