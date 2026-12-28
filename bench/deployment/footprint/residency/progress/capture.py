"""Measure HTTP application entry without changing the client or library."""
from bisect import bisect_right
import json
import os
from pathlib import Path
import resource
import sys

from ..pauses.capture import PEERS, WAVES, baseline, driver, limit, schedule, traffic, turnover
from ..report import require

FILES = ("client", "stock/jit/Http11.dll", "stock/Probe")
PERIOD = driver.paced.clocks.INTERVAL_NS


def artifacts(root):
    return {key: baseline.digest(root / key) for key in FILES}


def summarize(row, raw, timestamps):
    before, _, go, done, _, sampled = row["sample_times"]
    require(len(timestamps) == PEERS * (WAVES + 2), "GET count")
    require(0 < min(timestamps[:PEERS]) <= max(timestamps[:PEERS]) <= before
            and min(timestamps[-PEERS:]) >= sampled, "sweep boundaries")
    # All peers finish before the next barrier. Only the order *within*
    # a wave can differ between timestamp acquisition and reserving a slot.
    groups = []
    previous = go
    for i, triples in enumerate(raw["waves"], 1):
        marks = sorted(timestamps[i * PEERS:(i + 1) * PEERS])
        require(previous <= marks[0] <= marks[-1] <= done, "entry outside wave order")
        previous = marks[-1]
        starts, sent, checked = map(sorted, zip(*triples))
        groups.append((starts, sent, [t - go for t in marks], checked))

    # Per-request start <= entry <= checked implies the same order
    # for each rank. No assumption that the same peer has that rank.
    lower, upper = 0, done - go - row["wall_ns"]
    records = []
    for starts, sent, entries, checked in groups:
        left = max(e - c for e, c in zip(entries, checked, strict=True))
        right = min(e - s for e, s in zip(entries, starts, strict=True))
        lower, upper = max(lower, left), min(upper, right)
        records.append([starts[-1], sent[-1], entries[-1], left, right])
    require(lower <= upper, "no common monotonic origin")
    for i, (record, (starts, sent, entries, checked)) in enumerate(zip(records, groups, strict=True), 1):
        deadline = i * PERIOD
        record.extend([bisect_right(starts, deadline), bisect_right(sent, deadline),
                       bisect_right(entries, deadline + lower), bisect_right(entries, deadline + upper),
                       bisect_right(checked, deadline)])
    row["sample_times"] = [t - before for t in row["sample_times"]]
    row["progress"] = records


def launch(root, arm, pins):
    with limit.host(root / arm, "stock", True) as (proc, settings):
        ids = baseline.identity(proc.pid)
        require(len(ids) == 1 and baseline.digest(Path(f"/proc/{proc.pid}/exe")) == pins["stock/Probe"],
                "server identity")
        turnover.repeated.seed(baseline.PORT, bytes(range(3)))
        row, raw = traffic(root, proc, ids)
        proc.stdin.write("entries\n")
        proc.stdin.flush()
        stamps = list(map(int, baseline.run.line(proc).split(",")))
        summarize(row, raw, stamps)
        row["config"] = settings
        return row


def capture(root, output):
    require(__debug__ and os.sched_getaffinity(0) == driver.paced.SERVER, "reserve server CPUs 0-3")
    require(os.getenv("DOTNET_PROCESSOR_COUNT") == "4" and not any(
        s.upper().startswith(("DOTNET_GC", "COMPLUS_GC", "DOTNET_EVENTPIPE")) for s in os.environ),
        "unexpected environment")
    pins = artifacts(root)
    with output.open("x") as log:
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = launch(root, arm, pins)
            print(json.dumps(dict(row, batch=batch, arm=arm), separators=(",", ":")), file=log, flush=True)
    require(pins == artifacts(root), "changed artifacts")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
