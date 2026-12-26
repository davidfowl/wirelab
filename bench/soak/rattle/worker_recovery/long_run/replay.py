"""Check the original three-period RSS comparison alongside each longer run."""
import argparse
import subprocess
from itertools import pairwise
from pathlib import Path

from bench.soak import run
from ..burst.replay import verify as verify_trial
from ..report import read, require
from ..resident.measure import WAVES, check_counts
from ..turnover.replay import verify_period
from .measure import PLAN, SCHEDULE


def growth(quiet):
    cold = max(quiet[1:3])
    half = len(quiet) // 2
    early, late = max(quiet[:half]), max(quiet[half:])
    # A rise after a dip counts even if the process never reaches a new high.
    rises = [i for i, (a, b) in enumerate(pairwise(quiet), 2) if b > a]
    return dict(first_kib=quiet[0], cold_kib=cold, cold_miss=int(cold > quiet[0] * run.GROWTH),
                early_kib=early, late_kib=late, growth_miss=int(late > early * run.GROWTH),
                last_rise=max(rises, default=0), late_rises=sum(i > half for i in rises))


def rollup(rows):
    # The snapshots follow the original quiet readings. Preserve both clocks.
    for row in rows:
        rss = row.get("quiet_rollup_kib", 0)
        require(rss > 0 and 0 <= row.get("anon_kib", -1) <= rss and
                0 <= row.get("private_dirty_kib", -1) <= rss and row.get("swap_kib", -1) >= 0,
                "quiet rollup")
    peaks = {k: max(row[k] for row in rows)
             for k in ("quiet_rollup_kib", "anon_kib", "private_dirty_kib", "swap_kib")}
    peaks["quiet_over"] = int(peaks["quiet_rollup_kib"] > rows[0]["ceiling_kib"])
    return peaks


def add_metrics(trial, attempt, rows):
    for row in rows:
        require(row.get("driver_ns", 0) > 0 and "queued_ns" in row, "missing scheduler counters")
    trial.update(process_cpu_us=attempt["process_cpu_us"], ceiling_kib=rows[0]["ceiling_kib"],
                 slowest_ms=max(r["slowest_ms"] for r in rows), gap_ns=max(r["gap_ns"] for r in rows))
    for key in ("errors", "refused", "active_ns", "server_cpu_ns", "client_cpu_ns",
                "observer_cpu_ns", "driver_ns", "queued_ns"):
        trial[key] = sum(r[key] for r in rows)


def verify(attempts, samples, waves, *, schedule=tuple((work, "baseline") for work in SCHEDULE)):
    require(len(attempts) == len(schedule), "start count")
    require(len(waves) == len(samples) * WAVES, "wave count")
    hashes = {}
    trials, offset = [], 0
    for start, (work, build) in enumerate(schedule):
        attempt = attempts[start]
        require((attempt["start"], attempt["work"], attempt["build"]) == (start, work, build),
                "trial order")
        digest = attempt["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        require(hashes.setdefault(build, digest) == digest, "changed binary")
        end = offset + PLAN[work][1]
        rows = samples[offset:end]
        trial = verify_trial(rows, attempt, work_plan=PLAN, check_counts=check_counts)
        for i, row in enumerate(rows, offset):
            require(row["cut"] == row["reset"] == 0, "unexpected disconnect")
            verify_period(row, waves[i * WAVES:(i + 1) * WAVES], 0, 0)
        trial.update(growth([r["quiet_kib"] for r in rows]))
        trial.update(rollup(rows))
        require(attempt["cold_miss"] == trial["cold_miss"], "cold growth verdict")
        require(attempt["last_rise"] == trial["last_rise"], "last rise")
        require(attempt["quiet_over"] == trial["quiet_over"], "quiet peak verdict")
        trial["release_miss"] = int(any(trial[k] for k in ("misses", "over", "cold_miss", "quiet_over")))
        add_metrics(trial, attempt, rows)
        trials.append(trial)
        offset = end
    require(offset == len(samples), "extra periods")
    require(len(set(hashes.values())) == len(hashes), "identical binaries")
    return trials


def check_lean(samples, trials):
    counts = [PLAN[t["work"]][1] for t in trials]
    require(len(samples) == sum(counts), "Lean sample count")
    readings = iter(samples)
    sequences = [",".join(str(next(readings)["quiet_kib"]) for _ in range(n)) for n in counts]
    model = Path(__file__).with_name("Recovery.lean")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", model, *sequences],
                                     text=True)
    results = [line for line in output.splitlines() if line.startswith("passes ")]
    for trial, result in zip(trials, results, strict=True):
        expected = f"passes {not trial['cold_miss']} {not trial['growth_miss']}".lower()
        require(result == expected, f"Lean growth disagreement at start {trial['start']}")


def summarize(folder, *, lean=False):
    data = [list(read(folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")]
    trials = verify(*data)
    if lean:
        check_lean(data[1], trials)
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--lean", action="store_true", help="also check both ratios with Lean")
    args = parser.parse_args()
    records = summarize(args.folder, lean=args.lean)
    print(*records[0])
    for row in records:
        print(*row.values())
    print("Starts", len(records), "cold growth misses", sum(r["cold_miss"] for r in records),
          "full growth misses", sum(r["growth_miss"] for r in records),
          "peak misses", sum(r["over"] for r in records),
          "quiet rollup misses", sum(r["quiet_over"] for r in records),
          "starts with any miss", sum(r["release_miss"] for r in records))
