"""Join each client port to one worker trace in a complete #257 diagnostic."""
import argparse
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from bench.soak import run
from ..burst.replay import verify
from ..report import read, require
from ..resident.measure import WAVES, check_counts
from ..turnover.measure import PLAN, SLOTS
from ..turnover.replay import verify_period
from .capture import ORDER, ROUNDS, WORK


class Worker(NamedTuple):
    index: int
    port: int
    calls: int
    full: int
    release: int
    accepted: int
    retired: int
    finished: int


def workers(lines, build, digest):
    lines = iter(lines)
    require(next(lines, "") == "Rattle soak SHA-256 " + digest, "wrong executable")
    ports, last = {}, {}
    for line in lines:
        fields = line.split()
        require(len(fields) == 9 and fields[0] == "worker", "malformed trace")
        w = Worker(*map(int, fields[1:]))
        require(0 <= w.index <= run.WORKERS and 0 < w.port <= 65535 and w.calls > 0,
                "worker identity")
        require(w.port not in ports, "ambiguous port")
        require(0 < w.accepted <= w.retired <= w.finished, "worker timestamps")
        require(w.accepted >= last.get(w.index, 0), "worker reused before finish")
        require(w.full in (0, 1) and w.release == (w.full and build == "cleanup"),
                "cleanup rule")
        last[w.index] = w.finished
        ports[w.port] = w
    return ports


def overlap(events, t):
    # Count full-upload marker windows even for the no-call control.
    return sum(w.full and w.retired <= t < w.finished for w in events)


def lanes(rows, count):
    result = {(r["period"], r["wave"], r["lane"]): r for r in rows}
    expected = {(p, w, i) for p in range(ROUNDS) for w in range(WAVES) for i in range(count)}
    require(result.keys() == expected and len(rows) == len(expected), "lane coverage")
    return result


def uploads_for_start(rows, ports, gets):
    lanes(rows, SLOTS)
    used = {r["port"] for r in rows}
    require(len(used) == len(rows) and used == {p for p, w in ports.items() if w.full},
            "upload identity")
    for r in rows:
        w = ports[r["port"]]
        require(w.calls == 2 and 0 < r["connect"] <= r["opened"] <= r["reserve"] <= r["grant"],
                "upload and successor")
        require(r["connect"] <= w.accepted <= r["grant"] <= w.retired, "accept or grant")
    replacements, windows = [], []
    previous = 0
    for period in range(ROUNDS):
        for wave in range(WAVES):
            batch = [r for r in rows if (r["period"], r["wave"]) == (period, wave)]
            first = min(r["connect"] for r in batch)
            steady = [r for r in gets if (r["period"], r["wave"]) == (period, wave)]
            require(previous <= first and max(r["grant"] for r in batch) <=
                    min(r["scheduled"] for r in steady), "wave chronology")
            previous = max(r["complete"] for r in steady)
            if wave == 0:
                continue
            accepted = min(ports[r["port"]].accepted for r in batch)
            reserve = min(r["reserve"] for r in batch)
            windows.append(tuple(overlap(ports.values(), t) for t in (first, accepted, reserve)))
            replacements.extend(ports[r["port"]].accepted - r["connect"] for r in batch)
    return replacements, windows


def steady_for_start(rows, ports, samples):
    by_lane = lanes(rows, run.STEADY)
    used = set()
    for period, sample in enumerate(samples):
        times = []
        for lane in range(run.STEADY):
            group = [by_lane[period, wave, lane] for wave in range(WAVES)]
            port = group[0]["port"]
            require(port in ports and port not in used and all(r["port"] == port for r in group),
                    "steady connection changed")
            used.add(port)
            worker = ports[port]
            require(not worker.full and worker.calls == WAVES, "steady handlers")
            previous = 0
            for r in group:
                stamps = [r[k] for k in ("scheduled", "entered", "submitted", "drained", "header", "complete")]
                require(0 < stamps[0] and previous <= stamps[0] and
                        all(a <= b for a, b in pairwise(stamps)), "GET timestamps")
                require(worker.accepted <= r["header"] and r["submitted"] <= worker.retired,
                        "GET outside connection")
                times.append((r["complete"] - r["entered"]) / 1e9)
                previous = r["complete"]
        times.sort()
        for field, index in (("p50_ms", len(times) // 2), ("p99_ms", len(times) * 99 // 100),
                             ("slowest_ms", -1)):
            require(round(times[index] * 1000, 2) == sample[field], "GET latency")
    return max(r["entered"] - r["scheduled"] for r in rows)


def summarize(folder):
    attempts, samples, waves, uploads, gets = (
        list(read(folder, name + ".csv")) for name in ("attempts", "samples", "waves", "uploads", "gets"))
    require(len(attempts) == len(ORDER) and len(samples) == ROUNDS * len(ORDER)
            and len(waves) == WAVES * len(samples), "schedule")
    require(all(r["start"] in range(len(ORDER)) for r in uploads + gets), "unexpected start")
    digest = attempts[0]["sha256"]
    require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
    results = []
    for start, build in enumerate(ORDER):
        attempt = attempts[start]
        require((attempt["work"], attempt["start"], attempt["build"], attempt["sha256"])
                == (WORK, start, build, digest), "start identity")
        batch = samples[start * ROUNDS:(start + 1) * ROUNDS]
        summary = verify(batch, attempt, work_plan=PLAN, check_counts=check_counts)
        for i, sample in enumerate(batch, start * ROUNDS):
            verify_period(sample, waves[i * WAVES:(i + 1) * WAVES], 0, 0)
        stream = (folder / f"workers-{start}.txt").read_text().splitlines()
        ports = workers(stream, build, digest)
        steady = [r for r in gets if r["start"] == start]
        delay = steady_for_start(steady, ports, batch)
        latencies, windows = uploads_for_start([r for r in uploads if r["start"] == start], ports, steady)
        eligible = [w.finished - w.retired for w in ports.values() if w.full]
        summary.update(max_accept_us=max(latencies) / 1000, max_window_us=max(eligible) / 1000,
                       max_dispatch_us=delay / 1000, windows=windows,
                       server_us=round(sum(r["server_cpu_ns"] for r in batch) / summary["served"] / 1000, 1),
                       queued_ms=round(sum(r["queued_ns"] for r in batch) / 1e6, 1))
        results.append(summary)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    for row in summarize(parser.parse_args().folder):
        print(row)
