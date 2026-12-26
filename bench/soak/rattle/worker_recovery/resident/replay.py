"""Reconcile each upload wave with its enclosing native process and period."""
import argparse
from pathlib import Path

from bench.soak import run
from ..burst.replay import replay
from ..report import read, require
from .measure import ORDER, PLAN, SLOTS, STREAM, WAVES, check_counts


def verify_waves(sample, waves, *, early=False):
    require(len(waves) == WAVES, "missing wave")
    size = 1 if sample["work"] == "tiny" else run.LARGEST
    free = run.BUDGET if sample["build"] == "stream" else 0
    if early:
        require(sample["build"] == "baseline" and sample["workers"] == SLOTS, "early probe mode")
        free = run.LARGEST
    for index, wave in enumerate(waves):
        if early:
            require(wave.get("probe_grants") == SLOTS - 1, "probe position")
            require(0 < wave.get("prefix_ns", 0) < wave.get("credit_ns", 0)
                    < wave.get("last_grant_ns", 0) < wave["elapsed_ns"], "grant order")
        else:
            require("probe_grants" not in wave, "unexpected early probe")
        require(wave["wave"] == index and all(wave[k] == sample[k] for k in ("work", "start", "build", "period")),
                "wave order")
        require((wave["size"], wave["grants"], wave["echoes"], wave["markers"]) ==
                (size, SLOTS, run.STEADY, SLOTS), "wave workload")
        require(wave["same"] == SLOTS + run.STEADY + 1, "connection replaced")
        require(wave["free_before"] == free and wave["free_after"] == run.BUDGET, "wave credit")
        if sample["build"] == "held":
            require(wave["held"] == SLOTS * size and wave["returned"] == 0, "live payload")
            require(wave["polls"] > 0 and wave["held_kib"] > 0, "missing hold observation")
        else:
            # The ungated handlers have no live-byte counter.
            require((wave["held"], wave["returned"], wave["polls"], wave["held_kib"]) == (-1, -1, 0, 0),
                    "unexpected baseline hold observation")
        require(wave["after_kib"] > 0 and wave["elapsed_ns"] > 0, "empty wave observation")
    require(sum(w["elapsed_ns"] for w in waves) <= sample["active_ns"], "wave clock")
    peak = max(max(w["held_kib"], w["after_kib"]) for w in waves)
    require(peak == sample.get("wave_peak_kib"), "wave peak")


def summarize(attempts, samples, waves, streaming=False):
    trials = replay(attempts, samples, order=STREAM if streaming else ORDER,
                    work_plan=PLAN, check_counts=check_counts)
    require(len(waves) == len(samples) * WAVES, "wave count")
    for i, sample in enumerate(samples):
        verify_waves(sample, waves[i * WAVES:(i + 1) * WAVES])
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--stream", action="store_true")
    args = parser.parse_args()
    records = summarize(*(list(read(args.folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")),
                        streaming=args.stream)
    print(*records[0])
    for row in records:
        print(*row.values())
    print("Starts with a recorded miss", sum(bool(r["misses"] or r["over"]) for r in records), "of", len(records))
