"""Compare the same two Rattle builds on repeated uploads and shorter workloads."""
import argparse
from itertools import groupby
from pathlib import Path

from ..allocation.bounded.replay import memory
from ..allocation.replay import load
from ..burst.replay import replay
from ..long_run.replay import add_metrics, check_lean, verify as verify_long
from ..report import require
from .measure import EXTRA, ORDER, SCHEDULE


def verify(attempts, samples, waves, extra_attempts, extra_samples, *, lean=False):
    full = verify_long(attempts, samples, waves, schedule=SCHEDULE)
    extra = replay(extra_attempts, extra_samples, order=ORDER, work_plan=EXTRA)
    require({a["build"]: a["sha256"] for a in attempts} ==
            {a["build"]: a["sha256"] for a in extra_attempts}, "binary changed between comparisons")
    if lean:
        check_lean(samples, full)

    trials = full + extra
    periods = groupby(samples + extra_samples, key=lambda r: (r["work"], r["start"]))
    for trial, attempt, (_, group) in zip(trials, attempts + extra_attempts, periods, strict=True):
        rows = list(group)
        trial.update(memory(rows))
        if trial["work"] in EXTRA:
            # No additional quiet snapshot or separate cold window on short runs.
            add_metrics(trial, attempt, rows)
            trial["release_miss"] = int(bool(trial["misses"] or trial["over"]))
        trial["observed_peak_kib"] = max(trial["high"], trial.get("quiet_rollup_kib", 0))
        trial.update(steady_min=min(r["steady_min"] for r in rows),
                     steady_max=max(r["steady_max"] for r in rows),
                     cut=sum(r["cut"] for r in rows), reset=sum(r["reset"] for r in rows))
        if trial["work"] != "mixed":
            require(trial["cut"] == trial["reset"] == 0, "unexpected disconnect")
    return trials


def pairs(trials):
    """Normalise AB and BA into ordinary, targeted pairs in measurement order."""
    it = iter(trials)
    for left, right in zip(it, it, strict=True):
        require(left["work"] == right["work"] and left["start"] + 1 == right["start"], "pair order")
        require({left["build"], right["build"]} == set(ORDER), "pair identity")
        if left["work"] != "mixed":
            require(left["served"] == right["served"], "unequal work")
        yield (left, right) if left["build"] == "baseline" else (right, left)


def summarize(folder, *, lean=False):
    return verify(*load(folder), lean=lean)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--lean", action="store_true", help="check both growth decisions on long runs with Lean")
    args = parser.parse_args()
    records = summarize(args.folder, lean=args.lean)
    print(*records[0])
    for row in records:
        print(*(row.get(key, "-") for key in records[0]))
    for build in dict.fromkeys(ORDER):
        rows = [r for r in records if r["build"] == build]
        full = [r for r in rows if r["work"] not in EXTRA]
        print(build, len(rows), "starts,", sum(r["growth_miss"] for r in rows), "growth misses,",
              sum(r["peak_miss"] for r in rows), "sampled peak misses,",
              sum(r["release_miss"] for r in rows), "starts with any miss")
        print(build, len(full), "long starts,", sum(r["cold_miss"] for r in full), "cold growth misses,",
              sum(r["quiet_over"] for r in full), "quiet rollup misses")
    uploads = [(a, b) for a, b in pairs(records) if a["work"] not in EXTRA]
    for key in ("quiet", "observed_peak_kib", "process_cpu_us", "p99_ms"):
        print("Lower", key, "with targeted cleanup in", sum(b[key] < a[key] for a, b in uploads),
              "of", len(uploads), "upload pairs")
