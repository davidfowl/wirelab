"""Replay complete comparisons. The process exit verdict includes shutdown."""
import argparse
import csv
import math
from pathlib import Path

from bench.soak import run
from bench.soak.rattle.worker_recovery.compare import ORDER, WORKLOADS, check_work


def read(directory, filename):
    with (directory / filename).open() as stream:
        for row in csv.DictReader(stream):
            yield {key: (value if key in {"build", "work", "server", "sha256"}
                         else float(value) if key.endswith("_ms") else int(value))
                   for key, value in row.items()}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def summarize(attempts, samples):
    expected = [(work, i, build) for work in WORKLOADS for i, build in enumerate(ORDER)]
    require(len(attempts) == len(expected), "missing trial")
    hashes, offset = {}, 0
    for key, attempt in zip(expected, attempts, strict=True):
        work, start, build = key
        digest = attempt["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "invalid digest")
        require(hashes.setdefault(build, digest) == digest, "build changed")
        require(len(set(hashes.values())) == len(hashes), "same build")
        size = WORKLOADS[work][1]
        rows = samples[offset:offset + size]
        offset += size
        require(len(rows) == attempt["periods"] == size, "missing period")
        for r in [attempt, *rows]:
            require((r["work"], r["start"], r["build"]) == key, "wrong order")
            require(all(math.isfinite(v) and v >= 0 for v in r.values() if not isinstance(v, str)),
                    "invalid measurement")
        first = rows[0]
        limit = run.PLAN_KIB["Rattle"](first["empty_kib"])
        for period, r in enumerate(rows):
            require(r["period"] == period and r["server"] == "Rattle", "period identity")
            check_work(work, r)
            require(r["served"] > 0 and 0 < r["steady_min"] <= r["steady_max"], "no progress")
            require(r["p50_ms"] <= r["p99_ms"] <= r["slowest_ms"], "latency order")
            require(r["empty_kib"] == first["empty_kib"] and r["ceiling_kib"] == limit, "RSS plan")
            require(min(r[k] for k in ("client_cpu_ns", "server_cpu_ns", "active_ns")) > 0, "clock")
        peak = max(r[k] for r in rows for k in ("quiet_kib", "peak_kib", "before_settle_kib"))
        # For these two- and three-period trials the first half is one sample.
        growth = max(r["quiet_kib"] for r in rows[1:]) / first["quiet_kib"] if size > 1 else None
        memory_misses = int(peak > limit) + int(growth is not None and growth > run.GROWTH)
        require(attempt["misses"] >= memory_misses, "missing memory miss")
        # A recorded RSS miss must not hide a second failed check.
        observable = memory_misses
        for r in rows:
            observable += int(r["free"] != run.BUDGET) + min(3, r["errors"])
            observable += int(r["slowest_ms"] > 1000 * run.SLOWEST)
            observable += sum(r[k] > first[k] for k in ("threads", "sockets"))
        # The exit check and unrounded latency are not recoverable from CSV.
        require(attempt["misses"] >= observable, "unreported miss")
        count = sum(r["served"] for r in rows)
        active_us = sum(r["server_cpu_ns"] for r in rows) / 1000
        require(attempt["process_cpu_us"] + 1 >= active_us, "incomplete CPU interval")
        yield dict(work=work, start=start, build=build, served=count,
                   errors=sum(r["errors"] for r in rows), refused=sum(r["refused"] for r in rows),
                   active_us=round(active_us / count, 1),
                   total_us=round(attempt["process_cpu_us"] / count, 1),
                   worst_p99_ms=max(r["p99_ms"] for r in rows), peak_kib=peak,
                   quiet_kib=rows[-1]["quiet_kib"], growth_pct=round((growth - 1) * 100, 1) if growth else "-",
                   misses=attempt["misses"])
    require(offset == len(samples), "extra samples")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    rows = list(summarize(list(read(directory, "attempts.csv")), list(read(directory, "samples.csv"))))
    print(*rows[0].keys())
    for row in rows:
        print(*row.values())
