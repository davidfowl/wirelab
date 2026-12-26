"""Replay the same native binaries across full, small, paused and mixed uploads."""
import argparse
from pathlib import Path

from bench.soak import run
from ..burst.replay import replay
from ..report import read, require
from ..turnover.replay import WAVES, verify_period
from .measure import EXTRA, ORDER, PLAN, check_counts


def verify(attempts, samples, waves, extra_attempts, extra_samples, *, order=ORDER):
    trials = replay(attempts, samples, order=order, work_plan=PLAN, check_counts=check_counts)
    trials += replay(extra_attempts, extra_samples, order=order, work_plan=EXTRA)
    # Each replay already requires one distinct digest per build throughout.
    require({a["build"]: a["sha256"] for a in attempts} ==
            {a["build"]: a["sha256"] for a in extra_attempts}, "binary changed between comparisons")
    require(len(waves) == len(samples) * WAVES, "wave count")
    for i, sample in enumerate(samples):
        verify_period(sample, waves[i * WAVES:(i + 1) * WAVES], 0, 0)
    for row in extra_samples:
        if row["work"] == "partial":
            require(row.get("prefix_bytes") == 8 and row.get("free_during") == 0, "partial upload")
            paused, after = row.get("paused_kib", 0), row.get("after_kib", 0)
            require(min(paused, after) > 0 and row.get("wave_peak_kib") == max(paused, after),
                    "partial peak")
        else:
            require(all(row.get(k) == 0 for k in ("prefix_bytes", "free_during", "paused_kib", "after_kib"))
                    and row.get("wave_peak_kib") == row["rss_kib"], "unexpected pause")

    periods = iter(samples + extra_samples)
    plan = PLAN | EXTRA
    for trial in trials:
        rows = [next(periods) for _ in range(plan[trial["work"]][1])]
        require(all(row.get("driver_ns", 0) > 0 and "queued_ns" in row for row in rows),
                "missing scheduler counters")
        trial["slowest_ms"] = max(r["slowest_ms"] for r in rows)
        for key in ("errors", "refused", "cut", "reset"):
            trial[key] = sum(r[key] for r in rows)
        for key in ("active", "server_cpu", "client_cpu", "driver", "queued"):
            trial[key + "_ms"] = round(sum(r[key + "_ns"] for r in rows) / 1e6, 3)
    return trials


def load(folder):
    extra = folder / "extra"
    return (list(read(folder, "attempts.csv")), list(read(folder, "samples.csv")),
            list(read(folder, "waves.csv")), list(read(extra, "attempts.csv")),
            list(read(extra, "samples.csv")))


def check_capacity(rows, timed):
    """Recompute the expected uploads and distinguish instrumented adapters."""
    lengths = (0, 1, 40_001, 65_536, run.LARGEST)
    pattern = run.PATTERN * 2
    sums = {size: run.checksum(pattern[1:size + 1]) for size in lengths}
    expected = [(build, size, work) for build in ("baseline", "first")
                for size in lengths for work in ("fixed", "chunks")]
    hashes = {}
    for row, (build, size, work) in zip(rows, expected, strict=True):
        require((row["build"], row["size"], row["work"]) == (build, size, work), "capacity order")
        digest = row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "adapter digest")
        require(hashes.setdefault(build, digest) == digest and digest not in timed, "adapter changed")
        charge = size if work == "fixed" else run.LARGEST
        require((row["charge"], row["checksum"]) == (charge, sums[size]), "upload identity")
        capacity = row["capacity"]
        require(capacity >= size, "body exceeds capacity")
        if build == "first":
            require(capacity >= charge if size else capacity == 0, "first-slice capacity")
    require(len(set(hashes.values())) == 2, "same adapter")


def summarize(folder):
    data = load(folder)
    check_capacity(read(folder, "capacity.csv"), {a["sha256"] for a in data[0]})
    return verify(*data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    records = summarize(parser.parse_args().folder)
    print(*records[0])
    for row in records:
        print(*row.values())
    print("Starts with a recorded miss", sum(bool(r["misses"] or r["over"]) for r in records), "of", len(records))
