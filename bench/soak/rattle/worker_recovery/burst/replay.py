"""Check the native burst records and recompute observed peaks from period maxima."""
import argparse
import math
from pathlib import Path

from bench.soak import run
from bench.soak.rattle.worker_recovery.compare import check_work
from bench.soak.rattle.worker_recovery.report import read, require
from .measure import ORDER, WORK


def verify(rows, attempt):
    work = attempt["work"]
    count = WORK[work][1]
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
        check_work("mixed" if work == "mixed" else "fixed", row)
        require(row["samples"] >= 2 and 0 < row["gap_ns"] <= row["span_ns"] <= row["active_ns"], "clock")
        require(0 <= row["rss_ns"] <= row["span_ns"] and 0 <= row["rollup_ns"] <= row["span_ns"], "peak time")
        require(min(row["served"], row["server_cpu_ns"], row["virtual_kib"]) > 0, "empty observation")
        require(0 < row["observer_cpu_ns"] <= row["client_cpu_ns"], "observer CPU")
        require(row["empty_kib"] == first["empty_kib"] and row["ceiling_kib"] == limit, "plan")
        for key in ("rss_kib", "hwm_kib", "rollup_kib", "before_settle_kib", "peak_kib", "quiet_kib"):
            require(row[key] > 0, "empty reading")
            previous = max(previous, row[key])
        require(row["high_kib"] == previous, "running peak")
        require(0 < row["steady_min"] <= row["steady_max"] and row["errors"] == 0, "progress or errors")
        require(row["free"] == run.BUDGET and row["sockets"] <= first["sockets"]
                and row["threads"] <= first["threads"], "recovery")
        require(0 <= row["p50_ms"] <= row["p99_ms"] <= row["slowest_ms"], "latencies")
    require(attempt["over_peak"] == int(previous > limit), "lost sampled excess")
    # Preserve both the original driver verdict and the additional observed peak.
    growth = max(r["quiet_kib"] for r in rows[1:]) / first["quiet_kib"]
    old_peak = max(r[k] for r in rows for k in ("before_settle_kib", "peak_kib", "quiet_kib"))
    misses = (int(growth > run.GROWTH) + int(old_peak > limit)
              + sum(r["slowest_ms"] > run.SLOWEST * 1000 for r in rows))
    require(attempt["misses"] >= misses, "missing driver miss")
    successes = sum(r["served"] for r in rows)
    require(sum(r["server_cpu_ns"] for r in rows) <= 1000 * (attempt["process_cpu_us"] + 1), "server CPU")
    return dict(work=work, start=attempt["start"], build=attempt["build"], served=successes,
                cpu_us=round(attempt["process_cpu_us"] / successes, 1),
                p99_ms=max(r["p99_ms"] for r in rows), high=previous,
                rss=max(r["rss_kib"] for r in rows), rollup=max(r["rollup_kib"] for r in rows),
                virtual=max(r["virtual_kib"] for r in rows), quiet=rows[-1]["quiet_kib"],
                growth=round(100 * (growth - 1), 1), misses=attempt["misses"], over=attempt["over_peak"])


def replay(attempts, samples):
    expected = [(name, i, label) for name in WORK for i, label in enumerate(ORDER)]
    hashes, results, offset = {}, [], 0
    for key, trial in zip(expected, attempts, strict=True):
        name, start, label = key
        require(key == (trial["work"], trial["start"], trial["build"]), "trial order")
        digest = trial["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        require(hashes.setdefault(label, digest) == digest, "changed binary")
        end = offset + WORK[name][1]
        results.append(verify(samples[offset:end], trial))
        offset = end
    require(offset == len(samples) and len(set(hashes.values())) == 2, "coverage or identity")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    records = replay(list(read(folder, "attempts.csv")), list(read(folder, "samples.csv")))
    print(*records[0])
    for record in records:
        print(*record.values())
