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
from .eight.refund import counts
from .measure import COUNTS, ORDER, SLOTS, WORK, schedule

HERE = Path(__file__).parent


def verify(attempts, samples, waves, digest, bounded=None, *, eight=False, refund=False):
    hashes = {"baseline": digest}
    if bounded is not None:
        hashes["bounded"] = bounded
    for value in hashes.values():
        require(len(value) == 64 and bytes.fromhex(value).hex() == value, "invalid digest")
    require(len(set(hashes.values())) == len(hashes), "identical binaries")
    order = list(schedule(bounded is not None, eight=eight, refund=refund))
    if refund:
        hashes = dict.fromkeys(counts.ARMS, digest)
    require(len(attempts) == len(order), "process count")
    require(len(waves) == WAVES * len(samples), "wave count")
    require(run.WORKERS == COUNTS[0] == 64 and SLOTS == 8, "changed workload")
    trials = []
    offset = previous = 0
    for start, (work, workers, build) in enumerate(order):
        attempt = attempts[start]
        require((attempt["start"], attempt["work"], attempt["workers"], attempt["build"]) ==
                (start, work, workers, build), "process order")
        require(attempt["sha256"] == hashes[build], "wrong binary")
        require(previous < attempt["begin_ns"] < attempt["end_ns"], "overlapping trials")
        previous = attempt["end_ns"]
        lifetime = previous - attempt["begin_ns"]
        end = offset + WORK[work][1]
        rows = samples[offset:end]
        with patch.object(run, "WORKERS", workers):
            trial = verify_trial(rows, attempt, work_plan=WORK, check_counts=check_counts)
        for i, row in enumerate(rows, offset):
            require(row["workers"] == workers and row["threads"] == workers + 2,
                    "worker count")
            require(row["sockets"] == 2 and row["cut"] == row["reset"] == 0, "connections")
            require(row["p99_ms"] == row["slowest_ms"], "60 GETs must put p99 at maximum")
            # /proc/status gives virtual and resident sizes in the same read.
            require(row["virtual_kib"] >= row["rss_kib"], "resident exceeds virtual")
            batch = waves[i * WAVES:(i + 1) * WAVES]
            verify_period(row, batch, 0, 0, early=eight)
            if eight:
                # Each wave times 20 GETs after the last Continue. Bound each
                # order statistic by the same rank among their wave windows.
                # run.soak rounds to .01 ms, so allow half a unit.
                windows = sorted(w["elapsed_ns"] - w["last_grant_ns"] for w in batch)
                require(row["p99_ms"] * 1e6 <= windows[-1] + 5000, "GET maximum outside wave")
                require(row["p50_ms"] * 1e6 <= windows[WAVES // 2] + 5000, "GET median outside waves")
            require(sum(w["elapsed_ns"] for w in batch) <= row["span_ns"], "sampler span")
        if refund:
            counts.check(rows, build, work)
        trial.update(growth([r["quiet_kib"] for r in rows]))
        trial.update(rollup(rows))
        require(attempt["quiet_over"] == trial["quiet_over"], "quiet peak verdict")
        add_metrics(trial, attempt, rows)
        # run.quiet polls for at least two seconds outside each active window.
        require(trial["active_ns"] + len(rows) * 2_000_000_000 <= lifetime, "quiet time")
        # Coarse sanity only. schedstat can charge work across read boundaries.
        require(max(trial["driver_ns"], trial["queued_ns"]) <= lifetime, "driver clock")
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
    cases = [(workers, SLOTS) for workers in (*COUNTS, SLOTS)]
    for workers, grants in cases + [(SLOTS, SLOTS - 1)]:
        output = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Headroom.lean",
             str(workers), str(grants)], text=True)
        require(output.strip() == f"{grants + 1} {str(workers > grants).lower()}",
                "grant and probe assignment")


def data(folder):
    return [list(read(folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", default=(HERE / "sha256").read_text().strip())
    parser.add_argument("--bounded", help="expected second binary SHA-256")
    parser.add_argument("--lean", action="store_true")
    parser.add_argument("--eight", action="store_true", help="require the eight-worker probe order")
    parser.add_argument("--refund", action="store_true", help="require diagnostic counters for both arms")
    args = parser.parse_args()
    trials = verify(*data(args.folder), args.sha256, args.bounded,
                    eight=args.eight or args.refund, refund=args.refund)
    if args.lean:
        check_lean()
        if args.refund:
            counts.check_lean()
    keys = ("start", "work", "workers", "build", "first_kib", "quiet", "growth", "peak", "ceiling_kib",
            "over64", "over_plan", "misses", "cpu_us", "p99_ms", "driver_ns", "queued_ns")
    print(*keys)
    for trial in trials:
        print(*(trial[k] for k in keys))
