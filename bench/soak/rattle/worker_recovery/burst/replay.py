"""Check the native burst records and recompute observed peaks from period maxima."""
import argparse
import math
from pathlib import Path

from bench.soak import run
from bench.soak.rattle.worker_recovery.compare import check_work
from bench.soak.rattle.worker_recovery.report import read, require
from .measure import ORDER, WORK


LIVE = {"samples", "gap_ns", "span_ns", "rss_ns", "rollup_ns", "virtual_kib",
        "observer_cpu_ns", "rss_kib", "rollup_kib", "hwm_kib"}


def verify(rows, attempt, *, work_plan=WORK, sampled=True, check_counts=check_work):
    work = attempt["work"]
    count = work_plan[work][1]
    require(len(rows) == count, "missing period")
    for record in [attempt, *rows]:
        require(all(math.isfinite(v) and v >= 0 for v in record.values() if not isinstance(v, str)),
                "invalid measurement")
    previous = 0
    first = rows[0]
    limit = run.PLAN_KIB["Rattle"](first["empty_kib"])
    for period, row in enumerate(rows):
        require(row["period"] == period and row["server"] == "Rattle", "period")
        require(all(row[k] == attempt[k] for k in ("work", "start", "build")), "trial")
        check_counts(work if work in ("mixed", "reconnect") else "fixed", row)
        require(min(row[k] for k in ("served", "server_cpu_ns", "client_cpu_ns", "active_ns")) > 0,
                "empty observation")
        peaks = ("before_settle_kib", "peak_kib", "quiet_kib")
        if "initial_kib" in row:
            peaks += ("initial_kib",)
        if "wave_peak_kib" in row:
            peaks += ("wave_peak_kib",)
        if sampled:
            require(LIVE <= row.keys(), "missing sampler data")
            require(row["samples"] >= 2 and 0 < row["gap_ns"] <= row["span_ns"] <= row["active_ns"], "clock")
            require(max(row["rss_ns"], row["rollup_ns"]) <= row["span_ns"], "peak time")
            require(row["virtual_kib"] > 0 and 0 < row["observer_cpu_ns"] <= row["client_cpu_ns"], "observer")
            peaks += ("rss_kib", "hwm_kib", "rollup_kib")
        else:
            require(LIVE.isdisjoint(row), "sampler data in plain run")
        require(row["empty_kib"] == first["empty_kib"] and row["ceiling_kib"] == limit, "plan")
        for key in peaks:
            require(row[key] > 0, "empty reading")
            previous = max(previous, row[key])
        require(row["high_kib"] == previous, "running peak")
        require(0 < row["steady_min"] <= row["steady_max"] and row["errors"] == 0, "progress or errors")
        require(row["served"] >= (run.STEADY - 1) * row["steady_min"] + row["steady_max"],
                "impossible steady progress")
        require(row["free"] == run.BUDGET and row["sockets"] <= first["sockets"]
                and row["threads"] <= first["threads"], "recovery")
        require(0 <= row["p50_ms"] <= row["p99_ms"] <= row["slowest_ms"], "latencies")
    require(attempt["over_peak"] == int(previous > limit), "lost sampled excess")
    # Preserve both the original driver verdict and the additional observed peak.
    half = count // 2
    before = max(r["quiet_kib"] for r in rows[:half])
    after = max(r["quiet_kib"] for r in rows[half:])
    growth = after / before
    old_peak = max(r[k] for r in rows for k in ("before_settle_kib", "peak_kib", "quiet_kib"))
    misses = (int(after > before * run.GROWTH) + int(old_peak > limit)
              + sum(r["slowest_ms"] > run.SLOWEST * 1000 for r in rows))
    require(attempt["misses"] >= misses, "missing driver miss")
    successes = sum(r["served"] for r in rows)
    require(sum(r["server_cpu_ns"] for r in rows) <= 1000 * (attempt["process_cpu_us"] + 1), "server CPU")

    def maximum(key):
        return max(r[key] for r in rows) if sampled else None

    return dict(work=work, start=attempt["start"], build=attempt["build"], served=successes,
                cpu_us=round(attempt["process_cpu_us"] / successes, 1),
                p99_ms=max(r["p99_ms"] for r in rows), high=previous,
                rss=maximum("rss_kib"), rollup=maximum("rollup_kib"),
                virtual=maximum("virtual_kib"), quiet=rows[-1]["quiet_kib"],
                growth=round(100 * (growth - 1), 1), misses=attempt["misses"], over=attempt["over_peak"])


def replay(attempts, samples, *, order=ORDER, work_plan=WORK, sampled=True, check_counts=check_work):
    expected = [(name, i, label) for name in work_plan for i, label in enumerate(order)]
    hashes, results, offset = {}, [], 0
    for key, trial in zip(expected, attempts, strict=True):
        name, start, label = key
        require(key == (trial["work"], trial["start"], trial["build"]), "trial order")
        digest = trial["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        require(hashes.setdefault(label, digest) == digest, "changed binary")
        end = offset + work_plan[name][1]
        results.append(verify(samples[offset:end], trial, work_plan=work_plan, sampled=sampled,
                              check_counts=check_counts))
        offset = end
    require(offset == len(samples) and len(set(hashes.values())) == len(set(order)) >= 2,
            "coverage or identity")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    records = replay(list(read(folder, "attempts.csv")), list(read(folder, "samples.csv")))
    print(*records[0])
    for record in records:
        print(*record.values())
