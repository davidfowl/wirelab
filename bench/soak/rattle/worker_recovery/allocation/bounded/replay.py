"""Compare three upload collectors without rounding away memory limit misses."""
import argparse
from itertools import groupby
from pathlib import Path

from bench.soak import run
from ...report import require
from ..measure import PLAN
from ..replay import load, verify as verify_allocation
from .measure import ORDER


def memory(rows):
    # The later half includes both remaining readings in a three-period run.
    half = len(rows) // 2
    before = max(r["quiet_kib"] for r in rows[:half])
    after = max(r["quiet_kib"] for r in rows[half:])
    ceiling = rows[0]["ceiling_kib"]
    driver = max(r[k] for r in rows for k in ("before_settle_kib", "peak_kib", "quiet_kib"))
    # The shared replay recomputes high_kib from every driver and sampler reading.
    high = rows[-1]["high_kib"]
    return dict(early_kib=before, late_kib=after, ceiling_kib=ceiling, driver_peak_kib=driver,
                growth_miss=int(after > before * run.GROWTH), driver_peak_miss=int(driver > ceiling),
                peak_miss=int(high > ceiling), excess_kib=max(0, high - ceiling))


def verify(attempts, samples, waves, extra_attempts, extra_samples):
    trials = verify_allocation(attempts, samples, waves, extra_attempts, extra_samples, order=ORDER)
    periods = groupby(samples + extra_samples, key=lambda r: (r["work"], r["start"]))
    for trial, attempt, (_, rows) in zip(trials, attempts + extra_attempts, periods, strict=True):
        trial["process_cpu_us"] = attempt["process_cpu_us"]
        trial.update(memory(list(rows)))
    return trials


def summarize(folder):
    return verify(*load(folder))


def pairs(records, reference):
    """Count lower readings with equal work. Mixed traffic has variable request counts."""
    candidates = [r for r in records if r["work"] in PLAN and r["build"] == "bounded"]
    controls = [r for r in records if r["work"] in PLAN and r["build"] == reference]
    require(len(candidates) == 2 * len(PLAN), "missing full uploads")
    lowered = dict(high=0, process_cpu_us=0, p99_ms=0)
    for new, old in zip(candidates, controls, strict=True):
        require(new["work"] == old["work"] and new["start"] // 3 == old["start"] // 3,
                "different pair")
        require(new["served"] == old["served"], "unequal work")
        for key in lowered:
            lowered[key] += new[key] < old[key]
    return lowered


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    records = summarize(parser.parse_args().folder)
    print(*records[0])
    for row in records:
        print(*row.values())
    for reference in ("baseline", "first"):
        print("Lower across", 2 * len(PLAN), "full pairs against", reference, pairs(records, reference))
    for build in dict.fromkeys(ORDER):
        rows = [r for r in records if r["build"] == build]
        print(build, len(rows), "starts,", sum(r["growth_miss"] for r in rows), "growth misses,",
              sum(r["peak_miss"] for r in rows), "peak misses,",
              sum(bool(r["misses"] or r["over"]) for r in rows), "starts with any miss")
