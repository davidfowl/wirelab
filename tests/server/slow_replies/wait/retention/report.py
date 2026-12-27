"""Validate complete launches, probe charges and summarize matched runs."""
import argparse
from collections import Counter
from math import isfinite
from pathlib import Path
import re
from statistics import median

from ...dispatch.report import read, require
from .ownership import order
from .run import CASES, PIN, POLICIES, SETTINGS, schedule

PLAIN = {"ordinary": ("ordinary", "6 MiB"), "park": ("park", "6 MiB"), "small": ("ordinary", "3 B")}
WAVES = ("wave1", "wave2")
CHARGE = (6 << 20) + 81


def archive(folder=None):
    return {name: read(folder / (name + ".jsonl") if folder
                       else Path(__file__).with_name(name + ".jsonl.gz"))
            for name in [*PLAIN, "ownership", "short"]}


def validate_trace(wave, short=False, prior=0):
    data = wave["trace"]
    events = data["events"]
    _, peers, warm, count = CASES["6 MiB"]
    require(len(events) == warm + count and wave["dials"] == 0, "completion count or redial")
    next_request = Counter()
    for event in events:
        require(len(event) == 7 and all(type(v) is int and v >= 0 for v in event), "event shape")
        slot, sequence, parked, changed, charged, parks, returns = event
        require(slot < 512 and next_request[slot] == sequence < 100, "request order")
        next_request[slot] += 1
        require(int(parks > 0) == parked and changed <= parked, "worker transfer")
        require(returns == parks, "unbalanced calls")
        if not short:
            require(charged % CHARGE == 0 and charged <= (peers - 1) * CHARGE, "sample charge")
        prior += returns
    require(len(next_request) == peers, "connection count")
    if short:
        require(prior > 0 and data["remaining"] == prior, "missing one-byte control")
    else:
        require(data["remaining"] == 0, "outstanding charge")
    return prior


def check(series):
    builds = {}
    for name, rows in series.items():
        if name in PLAIN:
            expected = [(n, arm, *PLAIN[name]) for n, arm in schedule(tuple(SETTINGS))]
        else:
            trials = order() if name == "ownership" else [(1, "park")]
            expected = [(n, "default", p, "6 MiB") for n, p in trials]
        require([(r["round"], r["arm"], r["policy"], r["case"]) for r in rows] == expected, "rotation")
        previous = 0
        for row in rows:
            require(row["pin"] == PIN and row["cpus"] == [0, 1] and
                    row["libc"] == series["ordinary"][0]["libc"], "environment")
            require(row["settings"] == SETTINGS[row["arm"]], "malloc settings")
            key = ("plain" if name in PLAIN else name, row["policy"])
            for label, value in [(key, row["binary"]), ("load", row["load"])]:
                require(re.fullmatch("[a-f0-9]{64}", value) and builds.setdefault(label, value) == value,
                        "binary identity")
            require(row["idle_kib"] > 0 and previous < row["begin"], "launch")
            previous = row["begin"]
            prior = 0
            for k in WAVES:
                w = row[k]
                require(previous < w["ended"] and w["sampled"] - w["ended"] >= 10**9, "quiet interval")
                previous = w["sampled"]
                require(w["requests"] == CASES[row["case"]][-1] and 0 <= w["dials"] <= w["requests"],
                        "workload")
                require(0 < w["p50_us"] <= w["p99_us"] and isfinite(w["p99_us"]) and
                        min(w[t] for t in ("cpu_ns", "wall_ns", "closed_kib", "quiet_kib")) > 0,
                        "measures")
                require(("trace" in w) == (name not in PLAIN), "instrumentation")
                if name not in PLAIN:
                    prior = validate_trace(w, name == "short", prior)
            require(previous < row["finish"], "finish")
            previous = row["finish"]
    require(set(series) == {*PLAIN, "ownership", "short"} and len(set(builds.values())) == 7,
            "distinct binaries")
    launches = sorted((r["begin"], r["finish"]) for rows in series.values() for r in rows)
    require(all(a[1] < b[0] for a, b in zip(launches, launches[1:])), "overlap")


def metrics(row):
    a, b = (row[k] for k in WAVES)
    return dict(after1=a["quiet_kib"]/1024, after2=b["quiet_kib"]/1024,
                cpu_us=b["cpu_ns"]/b["requests"]/1000, p99_ms=b["p99_us"]/1000,
                rps=b["requests"]*1e9/b["wall_ns"])


def outside(values, key, groups):
    pairs = list(zip(values, groups["default"], groups["repeat"], strict=True))
    return (sum(v[key] < min(a[key], b[key]) for v, a, b in pairs),
            sum(v[key] > max(a[key], b[key]) for v, a, b in pairs))


def plain(rows):
    groups = {arm: [metrics(row) for row in rows if row["arm"] == arm] for arm in SETTINGS}
    for arm in ("default", "repeat", "one", "fixed"):
        values = groups[arm]
        print(arm, {k: round(median(v[k] for v in values), 3) for k in values[0]})
        if arm in ("one", "fixed"):
            print("  lower/higher than both controls", {k: outside(values, k, groups) for k in values[0]})


def report(series):
    check(series)
    for name in PLAIN:
        rows = series[name]
        print(name, "timed", sum(row[k]["requests"] for row in rows for k in WAVES))
        plain(rows)
    for policy in POLICIES:
        rows = [r for r in series["ownership"] if r["policy"] == policy]
        events = [e for row in rows for k in WAVES for e in row[k]["trace"]["events"]]
        print(policy, "completed, parked, changed, reservations, max per reply, second MiB",
              len(events), sum(e[2] for e in events), sum(e[3] for e in events), sum(e[5] for e in events),
              max(e[5] for e in events), round(median(metrics(row)["after2"] for row in rows), 2))
    print("short return", [series["short"][0][k]["trace"]["remaining"] for k in WAVES])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path)
    report(archive(parser.parse_args().folder))
