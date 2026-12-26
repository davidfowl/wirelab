"""Pair the ABBA records and ensure both ungated series used the same pool binary."""
import argparse
from pathlib import Path

from bench.soak import run
from ..report import read, require
from .measure import PLAN
from .replay import summarize


def records(folder, *, held=False, control=False):
    attempts, samples, waves = (list(read(folder, name))
                                for name in ("attempts.csv", "samples.csv", "waves.csv"))
    trials = summarize(attempts, samples, waves, held=held, control=control)
    offset = 0
    for result, attempt in zip(trials, attempts, strict=True):
        periods = PLAN[result["work"]][1]
        rows = samples[offset:offset + periods]
        offset += periods
        # Judge the unrounded readings, independently of the printed percentage.
        quiet = [r["quiet_kib"] for r in rows]
        result.update(digest=attempt["sha256"], first=quiet[0],
                      grew=max(quiet[1:]) > quiet[0] * run.GROWTH,
                      wait_ms=sum(r["queued_ns"] for r in rows) / 1e6)
    return trials


def compare(reference, control):
    require(len(reference) == len(control), "missing control")
    for left, right in zip(reference, control, strict=True):
        require((left["work"], left["start"]) == (right["work"], right["start"]), "pair mismatch")
        if left["build"] == "pool":
            require(right["build"] == "pool" and left["digest"] == right["digest"], "pool binary changed")
        else:
            require(left["build"] == "baseline" and right["build"] == "zero"
                    and left["digest"] != right["digest"], "wrong allocation control")


def pairs(trials):
    for offset in range(0, len(trials), 4):
        a, b, c, d = trials[offset:offset + 4]
        yield a, b
        yield d, c


def report(trials):
    matched = list(pairs(trials))
    print("work start build first_kib final_kib growth_pct peak_kib cpu_us get_p99_ms hits early_waves")
    for trial in trials:
        print(*(trial[k] for k in ("work", "start", "build", "first", "quiet", "growth",
                                   "high", "cpu_us", "p99_ms", "hits", "early_waves")))
    for side in zip(*matched, strict=True):
        print(side[0]["build"], "growth misses", sum(t["grew"] for t in side),
              "peak misses", sum(t["over"] for t in side), "starts", len(side))
    for key in ("high", "cpu_us", "p99_ms"):
        print(key, "lower / equal / higher", sum(b[key] < a[key] for a, b in matched),
              sum(b[key] == a[key] for a, b in matched), sum(b[key] > a[key] for a, b in matched))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    root = parser.parse_args().folder
    ordinary = records(root)
    gated = records(root / "held", held=True)
    zero = records(root / "control", control=True)
    compare(ordinary, zero)
    for series in (ordinary, gated, zero):
        report(series)
