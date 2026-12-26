"""Replay the worker-dependent budget and the original 64-worker ceiling."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.soak import run
from ..burst.replay import verify as verify_trial
from ..long_run.replay import add_metrics, growth, rollup
from ..report import read, require
from ..resident.measure import WAVES, check_counts
from ..turnover.replay import verify_period
from .measure import COUNTS, ORDER, SLOTS, WORK

HERE = Path(__file__).parent


def verify(attempts, samples, waves, digest):
    require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "invalid digest")
    require(len(attempts) == len(ORDER), "process count")
    require(len(waves) == WAVES * len(samples), "wave count")
    require(run.WORKERS == COUNTS[0] == 64 and SLOTS == 8, "changed workload")
    trials = []
    offset = previous = 0
    for start, (work, workers) in enumerate(ORDER):
        attempt = attempts[start]
        require((attempt["start"], attempt["work"], attempt["workers"], attempt["build"]) ==
                (start, work, workers, "baseline"), "process order")
        require(attempt["sha256"] == digest, "wrong binary")
        require(previous < attempt["begin_ns"] < attempt["end_ns"], "overlapping trials")
        previous = attempt["end_ns"]
        end = offset + WORK[work][1]
        rows = samples[offset:end]
        with patch.object(run, "WORKERS", workers):
            trial = verify_trial(rows, attempt, work_plan=WORK, check_counts=check_counts)
        for i, row in enumerate(rows, offset):
            require(row["workers"] == workers and row["threads"] == workers + 2,
                    "worker count")
            require(row["sockets"] == 2 and row["cut"] == row["reset"] == 0, "connections")
            require(row["p99_ms"] == row["slowest_ms"], "60 GETs must put p99 at maximum")
            verify_period(row, waves[i * WAVES:(i + 1) * WAVES], 0, 0)
        trial.update(growth([r["quiet_kib"] for r in rows]))
        trial.update(rollup(rows))
        require(attempt["quiet_over"] == trial["quiet_over"], "quiet peak verdict")
        add_metrics(trial, attempt, rows)
        require(trial["active_ns"] < previous - attempt["begin_ns"], "active time")
        high = max(trial["high"], trial["quiet_rollup_kib"])
        ceiling = run.PLAN_KIB["Rattle"](rows[0]["empty_kib"])
        require(trial["ceiling_kib"] == rows[0]["empty_kib"] + 32768 + 512 * workers
                and ceiling == rows[0]["empty_kib"] + 65536, "changed allowance")
        trial.update(workers=workers, peak=high, over64=int(high > ceiling),
                     over_plan=int(high > trial["ceiling_kib"]))
        trials.append(trial)
        offset = end
    require(offset == len(samples), "extra samples")
    return trials


def check_lean():
    for workers in (*COUNTS, SLOTS):
        output = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Headroom.lean",
             str(workers), str(SLOTS)], text=True)
        require(output.strip() == f"{SLOTS + 1} {str(workers > SLOTS).lower()}",
                "grant and probe assignment")


def data(folder):
    return [list(read(folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", default=(HERE / "sha256").read_text().strip())
    parser.add_argument("--lean", action="store_true")
    args = parser.parse_args()
    trials = verify(*data(args.folder), args.sha256)
    if args.lean:
        check_lean()
    keys = ("start", "work", "workers", "first_kib", "quiet", "growth", "peak", "ceiling_kib",
            "over64", "over_plan", "misses", "cpu_us", "p99_ms", "driver_ns", "queued_ns")
    print(*keys)
    for trial in trials:
        print(*(trial[k] for k in keys))
