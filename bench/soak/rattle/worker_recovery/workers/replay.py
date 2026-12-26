"""Reconcile the admitted heads with the workload and count each worker once."""
import argparse
import csv
from pathlib import Path

from ..burst.replay import replay
from ..report import read, require
from .measure import COUNT, ORDER, PAIRED, PLAN, PRIME


def counters(folder):
    with (folder / "visits.csv").open() as stream:
        rows = csv.reader(stream)
        require(next(rows, []) == ["work", "start", "period", "kind", *(f"w{i}" for i in range(COUNT))],
                "worker columns")
        for work, start, period, kind, *values in rows:
            require(len(values) == COUNT and all(v.isdecimal() for v in values), "worker counters")
            yield (work, int(start), int(period), kind), tuple(map(int, values))


def change(current, previous):
    require(all(a >= b for a, b in zip(current, previous, strict=True)), "counter decreased")
    active = {i for i, (a, b) in enumerate(zip(current, previous)) if a > b}
    return sum(current) - sum(previous), active


def coverage(trial, samples, visits):
    work, start = trial["work"], trial["start"]
    traffic = probes = (0,) * COUNT
    seen, seen_traffic = set(), set()
    for period in range(-1, len(samples)):
        def snapshot(kind):
            key, counts = next(visits, (None, None))
            require(key == (work, start, period, kind), "snapshot order")
            return counts

        before, traffic = traffic, snapshot("traffic")
        heads, busy = change(traffic, before)
        before, probes = probes, snapshot("probes")
        checks, probing = change(probes, before)
        if period < 0:
            require(heads == 0 and checks == 2 + (PRIME if work in PAIRED else 0), "startup probes")
            rss = samples[0]["initial_kib"]
        else:
            row = samples[period]
            completed = row["served"] + row["refused"]
            # Resets and stalled readers can reach admission without a counted reply.
            require(heads >= completed if work == "mixed" else heads == completed, "traffic heads")
            require(checks >= 2 + int(work == "empty" or work in PAIRED), "missing probes")
            rss = row["quiet_kib"]
        # Use the actual worker identities, including cross-category reuse (Seen.lean).
        active = busy | probing
        new, new_traffic = active - seen, busy - seen_traffic
        seen.update(active)
        seen_traffic.update(busy)
        yield dict(work=work, start=start, period=period, heads=heads, probes=checks, traffic=len(busy),
                   probe_only=len(probing - busy), combined=len(active), new_traffic=len(new_traffic),
                   new_any=len(new), seen_traffic=len(seen_traffic), seen_probe_only=len(seen - seen_traffic),
                   seen_any=len(seen), rss_kib=rss)


def summarize(attempts, samples, counts, plan=PLAN):
    trials = replay(attempts, samples, order=ORDER, work_plan=plan)
    visits, waves, offset = iter(counts), [], 0
    for trial in trials:
        end = offset + plan[trial["work"]][1]
        rows = samples[offset:end]
        offset = end
        for row in rows:
            require({"driver_ns", "queued_ns", "setup_ns", "setup_cpu_ns"} <= row.keys(), "driver data")
            require(row.get("initial_kib", 0) > 0, "initial RSS")
            for key in ("setup_ns", "setup_cpu_ns"):
                require((row[key] > 0) == (row["period"] == 0), "setup clock")
        if trial["build"] == "visits":
            waves.extend(coverage(trial, rows, visits))
    require(next(visits, None) is None, "extra snapshot")
    return trials, waves


def series(folder, paired=False):
    base = list(read(folder, "attempts.csv"))
    if paired:
        folder = folder / "paired"
        attempts = list(read(folder, "attempts.csv"))
        builds = {(a["build"], a["sha256"]) for a in base}
        require(len(builds) == 2 and all((a["build"], a["sha256"]) in builds for a in attempts),
                "different control binary")
    else:
        attempts = base
    return summarize(attempts, list(read(folder, "samples.csv")), counters(folder), PAIRED if paired else PLAN)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--paired", action="store_true", help="replay the paired/ setup control")
    args = parser.parse_args()
    trials, waves = series(args.folder, args.paired)
    for records in (trials, waves):
        print(*records[0])
        for record in records:
            print(*record.values())
    print("Starts with a recorded miss", sum(bool(r["misses"] or r["over"]) for r in trials), "of", len(trials))
