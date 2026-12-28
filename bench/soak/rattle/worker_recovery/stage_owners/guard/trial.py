"""Same fixed reservation. Only the listener's guarded idle cleanup changes."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from ... import compare, report as original
from ...current_bursts import report
from ...current_bursts.measure import Timed
from ...long_run import measure, replay
from ...report import require
from ...turnover import measure as turnover
from ..report import HERE, PERIODS, RECORDED

GUARD = "4ff66d91533751ecfd828c14ad41a35481e4b3f9a8aff9152c2fe172b5e6e930"
ARMS = ("stage", "guard")
PLAN = {work: turnover.PLAN[work] for work in ("fixed_rotate", "chunks_rotate")}
ORDER = ARMS + ARMS[::-1]


def schedule(reverse):
    arms = ARMS[::-1] if reverse else ARMS
    return tuple((work, name) for work in PLAN for name in arms)


def bursts(folder, builds, pins, reverse):
    order = schedule(reverse)
    if builds:
        with patch.object(turnover, "Turnover", Timed), patch.object(measure, "PLAN", PLAN), \
             patch.object(measure, "PERIODS", PERIODS):
            status = measure.measure(builds, order, folder)
    data = report.load(folder)
    attempts, samples, _ = data
    with patch.object(report, "SCHEDULE", order), patch.object(replay, "PLAN", PLAN):
        trials = report.check(*data)
    for attempt in attempts:
        require(attempt["sha256"] == pins[attempt["build"]], "build mismatch")
    seq = [[s["quiet_kib"] for s in samples if s["start"] == t["start"]] for t in trials]
    args = [",".join(map(str, row + [0] * 4)) for row in seq]
    lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Bounds.lean",
                                     *args], text=True).splitlines()
    for t, row, line in zip(trials, seq, lines, strict=True):
        require(line == f"{str(bool(t['cold_miss'])).lower()} no increase", "Lean growth")
        print(t["work"], t["build"], row, *(t[k] for k in (
            "high", "ceiling_kib", "cpu_us", "tail_wait_ms", "tail_exchange_ms",
            "slowest_ms", "errors", "release_miss")))
    failed = int(any(t["release_miss"] for t in trials))
    require(not builds or failed == status, "capture/replay mismatch")
    return failed


def short(folder, builds, pins):
    with patch.object(compare, "ORDER", ORDER), patch.object(original, "ORDER", ORDER):
        if builds:
            status = compare.compare(builds, folder)
        attempts, samples = [list(original.read(folder, name)) for name in ("attempts.csv", "samples.csv")]
        rows = list(original.summarize(attempts, samples))
    for attempt in attempts:
        require(attempt["sha256"] == pins[attempt["build"]], "build mismatch")
    for row in rows:
        print(*row.values())
    failed = int(any(t["misses"] for t in rows))
    require(not builds or failed == status, "capture/replay mismatch")
    return failed


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--builds", type=Path, help="capture from this directory before replay")
    parser.add_argument("--hashes", nargs=2, metavar=("STAGE", "GUARD"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reverse", action="store_true")
    mode.add_argument("--short", action="store_true")
    args = parser.parse_args()
    builds = {name: args.builds.resolve() / name for name in ARMS} if args.builds else None
    pins = dict(zip(ARMS, args.hashes or (RECORDED["stage"], GUARD), strict=True))
    if args.short:
        raise SystemExit(short(args.folder, builds, pins))
    raise SystemExit(bursts(args.folder, builds, pins, args.reverse))
