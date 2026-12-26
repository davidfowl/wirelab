"""Reconcile native calls, client chronology and memory at both probes."""
import argparse
from itertools import pairwise
from pathlib import Path
from statistics import median

from bench.soak import run
from ..burst.replay import verify
from ..handoff.replay import lanes
from ..report import read, require
from ..resident.measure import WAVES, check_counts
from ..turnover.measure import PLAN
from .capture import ORDER, ROUNDS, SLOTS, WORK, check_probe


def ordered(*times):
    return all(0 < a <= b for a, b in pairwise(times))


def verify_start(start, attempt, samples, waves, uploads, gets, probes, *, size=run.LARGEST):
    build = ORDER[start]
    require((attempt["start"], attempt["work"], attempt["build"]) == (start, WORK, build),
            "start identity")
    result = verify(samples, attempt, work_plan=PLAN, check_counts=check_counts)
    up, steady = lanes(uploads, SLOTS), lanes(gets, run.STEADY)
    require(len(waves) == ROUNDS * WAVES and len(probes) == 2 * len(waves), "missing probes")
    previous = 0
    for period, sample in enumerate(samples):
        require(sample["cut"] == sample["reset"] == 0, "interrupted exchange")
        high = 0
        latencies = []
        fixed = {}
        used = set()
        elapsed = 0
        for wave in range(WAVES):
            i = period * WAVES + wave
            w = waves[i]
            live, free = probes[2 * i:2 * i + 2]
            require((w["work"], w["build"], w["period"], w["wave"]) == (WORK, build, period, wave),
                    "wave order")
            require((w["grants"], w["count"], w["markers"], w["size"], w["echoes"]) ==
                    (SLOTS, SLOTS, SLOTS, size, run.STEADY) and w["polls"] > 0, "coverage")
            require((w["free_before"], w["free_after"]) ==
                    (run.BUDGET - SLOTS * size, run.BUDGET), "ledger")
            require((w["idle"], w["hits"]) == (-1, -1) and w["same"] == SLOTS + run.STEADY + 1
                    and w["stable"] == run.STEADY + 1 and w["replaced"] == (SLOTS if wave else 0),
                    "socket turnover")
            for expected, probe in enumerate((free, live)):
                require((probe["period"], probe["wave"], probe["live"]) == (period, wave, expected),
                        "probe order")
                check_probe(probe, build, bool(expected), size)
                require(0 < probe["port"] < 65536 and fixed.setdefault("probe", probe["port"]) ==
                        probe["port"], "control socket")
            require(previous <= w["begin"] and ordered(
                w["begin"], w["confirmed"], live["sent"], live["received"], w["tails"],
                w["checked"], w["restored"], free["sent"], free["received"], w["finish"]),
                "probe outside pause or recovery")
            for lane in range(SLOTS):
                u = up[period, wave, lane]
                require(previous <= u["connect"] and ordered(
                    u["connect"], u["opened"], w["begin"], u["reserve"], u["grant"],
                    w["confirmed"]), "grant chronology")
                require(0 < u["port"] < 65536 and u["port"] not in used, "upload port reused")
                used.add(u["port"])
            for lane in range(run.STEADY):
                g = steady[period, wave, lane]
                require(0 < g["port"] < 65536 and fixed.setdefault(lane, g["port"]) == g["port"],
                        "steady socket")
                require(ordered(w["confirmed"], g["scheduled"], g["entered"], g["submitted"],
                                g["drained"], g["header"], g["complete"], live["sent"]),
                        "GET outside pause")
                latencies.append((g["complete"] - g["entered"]) / 1e9)
            readings = [r[key] for r in (live, free) for key in ("before_kib", "after_kib")]
            require(min(readings) > 0 and w["high_kib"] == max(readings), "snapshot peak")
            high = max(high, w["high_kib"])
            previous = w["finish"]
            elapsed += previous - w["begin"]
        # The sampler starts before any socket and finishes after the
        # final probe. Include connection setup and gaps between waves.
        first = min(up[period, 0, lane]["connect"] for lane in range(SLOTS))
        require(elapsed <= previous - first <= sample["span_ns"], "turnover span")
        ports = set(fixed.values())
        require(len(ports) == run.STEADY + 1 and not ports & used, "socket collision")
        require(elapsed <= sample["active_ns"] and high == sample["wave_peak_kib"], "period bounds")
        latencies.sort()
        for key, index in (("p50_ms", len(latencies) // 2), ("p99_ms", len(latencies) * 99 // 100),
                           ("slowest_ms", -1)):
            require(round(latencies[index] * 1000, 2) == sample[key], "GET latency")
    result.update(dispatch_ms=max(g["entered"] - g["scheduled"] for g in gets) / 1e6,
                  server_us=sum(s["server_cpu_ns"] for s in samples) / result["served"] / 1000)
    return result


def summarize(folder, *, size=run.LARGEST):
    attempts = list(read(folder, "attempts.csv"))
    require(len(attempts) == len(ORDER), "missing start")
    digest = attempts[0]["sha256"]
    require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest and
            all(a["sha256"] == digest for a in attempts), "wrong binary")
    tables = [list(read(folder, name + ".csv"))
              for name in ("samples", "waves", "uploads", "gets", "probes")]
    require(all(0 <= r["start"] < len(ORDER) for rows in tables for r in rows), "unknown start")
    results = []
    for i, attempt in enumerate(attempts):
        parts = [[r for r in rows if r["start"] == i] for rows in tables]
        results.append(verify_start(i, attempt, *parts, size=size))
    return results, tables[-1]


def report(folder):
    results, probes = summarize(folder)
    for r in results:
        print(r["start"], r["build"], "quiet, growth %, peak, misses, over, active CPU us, dispatch ms, GET p99 ms",
              r["quiet"], r["growth"], r["high"], r["misses"], r["over"], round(r["server_us"], 1),
              round(r["dispatch_ms"], 2), r["p99_ms"])
    for build in dict.fromkeys(ORDER):
        for live in (1, 0):
            group = [r for r in probes if ORDER[r["start"]] == build and r["live"] == live]
            falls = [r["before_kib"] - r["after_kib"] for r in group]
            print(build, "paused" if live else "recovered", "falls", sum(n > 0 for n in falls),
                  "of", len(group), "KiB min median max", min(falls), median(falls), max(falls),
                  "server and client median us", median(r["end"] - r["begin"] for r in group) / 1000,
                  median(r["received"] - r["sent"] for r in group) / 1000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    report(parser.parse_args().folder)
