"""Check socket turnover and reconcile pool counters across each process lifetime."""
import argparse
from pathlib import Path

from bench.soak import run
from ..burst.replay import replay
from ..report import read, require
from ..resident.replay import verify_waves
from .measure import CAP, CONTROL, GATED, ORDER, PLAN, SLOTS, WAVES, check_counts


def verify_period(sample, waves, idle, hits, *, early=False):
    build = sample["build"]
    gated = build in GATED
    # Check identity before projecting the builds onto the resident experiment.
    require(all(w["build"] == build for w in waves), "wave build")
    mode = "held" if gated else "baseline"
    verify_waves(dict(sample, build=mode), [dict(w, build=mode) for w in waves], early=early)
    for wave in waves:
        rotate = sample["work"].endswith("_rotate") and wave["wave"] > 0
        require(wave["replaced"] == (SLOTS if rotate else 0), "upload turnover")
        require(wave["stable"] == run.STEADY + 1, "steady or control socket replaced")
        if build == "zero":
            require((wave["idle"], wave["hits"]) == (0, 0), "zero-slot retention")
            continue
        if build not in ("pool", "pooled"):
            require((wave["idle"], wave["hits"]) == (-1, -1), "unexpected pool counters")
            continue
        # Only the barrier guarantees that no buffer returns during checkout
        # (Reuse.lean, overlap). An empty pool always misses the first checkout.
        delta = wave["hits"] - hits
        require(idle <= delta <= (SLOTS if idle else SLOTS - 1), "pool hits")
        require(not gated or delta == idle, "early return behind barrier")
        idle = min(CAP, idle + SLOTS - delta)
        require(wave["idle"] == idle, "idle buffers")
        hits = wave["hits"]
    return idle, hits


def summarize(attempts, samples, waves, held=False, control=False):
    trials = replay(attempts, samples, order=CONTROL if control else GATED if held else ORDER,
                    work_plan=PLAN, check_counts=check_counts)
    require(len(waves) == len(samples) * WAVES, "wave count")
    offset = 0
    for trial in trials:
        idle = hits = 0
        # Initial idle buffers are the only possible hits without a
        # checkout after a return in this wave. The first wave starts cold.
        early = 0
        for _ in range(PLAN[trial["work"]][1]):
            rows = waves[offset * WAVES:(offset + 1) * WAVES]
            before = hits + idle
            idle, hits = verify_period(samples[offset], rows, idle, hits)
            if trial["build"] in ("pool", "pooled"):
                for row in rows:
                    early += int(row["hits"] > before)
                    before = row["hits"] + row["idle"]
            offset += 1
        trial["hits"] = hits if trial["build"] in ("pool", "pooled", "zero") else -1
        trial["early_waves"] = early if trial["hits"] >= 0 else -1
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--control", action="store_true")
    mode.add_argument("--held", action="store_true")
    args = parser.parse_args()
    records = summarize(*(list(read(args.folder, name)) for name in ("attempts.csv", "samples.csv", "waves.csv")),
                        held=args.held, control=args.control)
    print(*records[0])
    for row in records:
        print(*row.values())
    print("Starts with a recorded miss", sum(bool(r["misses"] or r["over"]) for r in records), "of", len(records))
