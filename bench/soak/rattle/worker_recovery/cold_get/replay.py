"""Recheck burst verdicts and reconcile incoming bytes with tasks in each process."""
import argparse
import json
from pathlib import Path
import subprocess

from bench.soak import run
from bench.soak.rattle.retention.fixed import SLOTS
from ..burst.replay import verify
from ..compare import REQUESTS, check_work
from ..live_buffer.body_size.workers.maps.observe import KEYS, validate
from ..live_buffer.body_size.workers.maps.replay import GROUPS, check_model
from ..report import require
from .capture import ORDER, WORK

HERE = Path(__file__).parent
# Earlier 65-worker idle observation less one 8,204 KiB thread region.
IDLE = 547616 - 8204


def wire(work, probes):
    def get(path, close=False):
        return len(b"GET " + path + b" HTTP/1.1\r\nHost: a\r\n" +
                   (b"Connection: close\r\n" if close else b"") + b"\r\n")

    count = sum(get(p.encode(), True) for p in probes)
    if work is None:
        return count
    if work == "tiny":
        post = b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
        granted = post + b"Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n0\r\n\r\n"
        refused = post + b"Content-Length: 1\r\n\r\n"
        return (count + get(b"/free") + SLOTS * (len(granted) + len(refused)) +
                sum(get(b"/echo?%d" % i + suffix)
                    for i in range(run.STEADY) for suffix in (b"", b"-2")))
    return count + sum(get(b"/echo?%d-%d" % (i, j))
                       for i in range(run.STEADY) for j in range(REQUESTS))


def project(work, cut, before):
    probes = cut["probes"]
    if work is None:
        require(probes == ["/free"], "startup query")
    else:
        require(len(probes) >= 2 and probes == ["/free"] * (len(probes) - 1) + ["/settle"],
                "quiet queries")
    maps = cut["maps"]
    require({"nh", "stack", "other"} <= maps.keys() <= GROUPS and cut["scan_ns"] > 0, "groups")
    for group in maps.values():
        require(group.keys() == set(KEYS) | {"regions"} and group["regions"] > 0 and
                all(type(v) is int for v in group.values()), "mapping fields")
        validate(group)
    counts = dict(seen=0, new=0, first=0, prior=0, idle=0, major=0, received=0)
    for old, now in zip(before, cut["tasks"], strict=True):
        require(len(now) == 3 and all(type(x) is int and x >= y for x, y in zip(now, old, strict=True)),
                "task counter regression")
        counts["seen"] += now[0] > 0
        counts["new"] += old[0] == 0 < now[0]
        kind = "prior" if old[0] else "first" if now[0] else "idle"
        counts[kind] += now[1] - old[1]
        counts["major"] += now[2] - old[2]
        counts["received"] += now[0] - old[0]
    require(counts["received"] == wire(work, probes), "wrong wire bytes")
    require(counts["seen"] <= run.WORKERS, "more readers than workers")
    return dict(**counts, nh=maps["nh"]["Size"], resident=maps["nh"]["Rss"],
                rss=cut["rss"], mapped=sum(t["Rss"] for t in maps.values()))


def check(record, start, work, digest):
    attempt, samples = record["attempt"], record["samples"]
    require((attempt["work"], attempt["start"], attempt["build"], attempt["sha256"]) ==
            (work, start, "ordinary", digest), "wrong order or executable")
    require(attempt["misses"] == len(record["reasons"]), "missing reasons")
    result = verify(samples, attempt, work_plan=WORK,
                    check_counts=lambda _, row: check_work("fixed" if work == "tiny" else work, row))
    first = samples[0]["quiet_kib"]
    later = max(row["quiet_kib"] for row in samples[1:])
    growth = [reason for reason in record["reasons"] if reason.startswith("quiet RSS")]
    require(growth == ([f"quiet RSS grew from {first} to {later} KiB"] if later > first * run.GROWTH else []),
            "growth verdict")
    for row in samples:
        require(row["threads"] == run.WORKERS + 2 and row["sockets"] == 2 and
                row["driver_ns"] > 0 and row["queued_ns"] >= 0 and row["cut"] == row["reset"] == 0,
                "unexpected resources")
    levels = [samples[0]["empty_kib"], *(row["quiet_kib"] for row in samples)]
    previous = [[0] * 3] * (run.WORKERS + 1)
    projections = []
    for index, (cut, rss) in enumerate(zip(record["cuts"], levels, strict=True)):
        require(cut["rss"] == rss, "wrong RSS")
        projections.append(project(work if index else None, cut, previous))
        previous = cut["tasks"]
    result.update(active_us=round(sum(s["server_cpu_ns"] for s in samples) / result["served"] / 1000, 1),
                  driver_ms=round(sum(s["driver_ns"] for s in samples) / 1e6, 1),
                  runnable_ms=round(sum(s["queued_ns"] for s in samples) / 1e6, 1),
                  map_peak=max(p["mapped"] for p in projections))
    return result, projections


def replay(path):
    records = list(map(json.loads, path.read_text().splitlines()))
    digest = records[0]["attempt"]["sha256"]
    require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
    trials = [check(record, index, work, digest)
              for index, (record, work) in enumerate(zip(records, ORDER, strict=True))]
    points = [p for _, cuts in trials for p in cuts]
    residuals = check_model([(IDLE, p["nh"], p["seen"]) for p in points])
    for point, value in zip(points, residuals, strict=True):
        point["residual"] = value
    transitions = [(a, b) for _, cuts in trials for a, b in zip(cuts, cuts[1:])]
    inputs = [(a["resident"], b["resident"], b["first"] + b["major"]) for a, b in transitions]
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Faults.lean",
         *(f"{a},{b},{faults}" for a, b, faults in inputs)], text=True, timeout=90)
    bounds = list(map(int, output.splitlines()))
    require(bounds == [max(0, b - a - 4 * faults) for a, b, faults in inputs], "fault bound")
    for (old, point), value in zip(transitions, bounds, strict=True):
        point["outside"] = value
        point["size_error"] = point["residual"] - old["residual"]
        point["fault_error"] = (point["resident"] - old["resident"]
                                - 4 * (point["first"] + point["prior"] + point["idle"]))
    for _, cuts in trials:
        cumulative = 0
        for point in cuts[1:]:
            cumulative += point["fault_error"]
            point["from_start"] = cumulative
    return trials


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=HERE / "first.jsonl")
    for summary, cuts in replay(parser.parse_args().path):
        print(summary)
        print(*cuts[0], "outside size_error fault_error from_start")
        for cut in cuts:
            print(*cut.values())
