"""Check identities, time windows and lock exclusion before reporting latency."""
from collections import namedtuple
import gzip
import json
from pathlib import Path
import re
from statistics import median
import sys

from .capture import ARMS, KEYS, PIN, base, on_time, schedule

Event = namedtuple("Event", """
    slot size accepted ready worker handler ask got copying copied done returned sending sent parked
""")
CASES = {"first": ([0, 1], False), "single": ([0], False), "immediate": ([0, 1], True),
         "keys": ([0, 1], True)}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def elapsed(row):
    return row["end"] - row["start"]


def disjoint(events):
    sections = sorted((e.got, e.done) for e in events)
    require(all(x[1] <= y[0] for x, y in zip(sections, sections[1:])), "overlap inside one mutex")


def phases(row):
    events = [Event(*event) for event in row["events"]]
    require(len(events) == 21 and len({e.slot for e in events}) == 21, "one record per active slot")
    for e in events:
        require(all(type(x) is int and x >= 0 for x in e), "invalid event")
        require(list(e[2:-1]) == sorted(e[2:-1]), "worker clock order")
        require(row["burst"] <= e.ready <= e.sent <= row["finish"], "visit outside trial")
    # Draining begins only after the small response. A worker still in
    # deliver at that point can finish a large send without parking.
    large = [e for e in events if e.size == len(base.LARGE)]
    require(all(e.parked == 1 or (e.parked == 0 and e.sent >= row["end"]) for e in large),
            "large reply completed before drain")
    small = [e for e in events if e.size == len(base.SMALL) and e.parked == 0]
    require(len(large) == 20 and len(small) == 1, "body or park mismatch")
    q, = small
    require(row["awake"] <= q.accepted and row["start"] <= q.ready and q.sending <= row["end"],
            "fresh request outside client window")
    disjoint(large if row["arm"] in ("splitTrace", "apartTrace") else events)

    # A client can finish before send returns. Intersect with the actual
    # measured interval. Never add copy overlap to the wait it explains.
    overlap = sum(max(0, min(q.got, e.copied) - max(q.ask, e.copying)) for e in large)
    wait = q.got - q.ask
    require(overlap <= wait, "copy overlap overcount")
    parts = dict(ready=q.ready - row["start"], queue=q.worker - q.ready,
                 other=(q.ask - q.worker) + (q.sending - q.got), wait=wait,
                 send=min(q.sent, row["end"]) - q.sending,
                 tail=max(0, row["end"] - q.sent))
    require(sum(parts.values()) == elapsed(row), "incomplete accounting")
    return dict(**parts, overlap=overlap, pending=sum(e.copied > row["start"] for e in large))


def check(rows, case, hashes):
    cpus, immediate = CASES[case]
    arms = KEYS if case == "keys" else ARMS
    require([(r["round"], r["arm"]) for r in rows] == list(schedule(arms)), "rotation")
    require(all(a["finish"] <= b["burst"] for a, b in zip(rows, rows[1:])), "overlapping trials")
    for r in rows:
        require(r["pin"] == PIN and r["cpus"] == cpus and r.get("immediate", False) is immediate,
                "wrong series")
        build = r["arm"]
        if case == "keys":
            require(r["key"] == ("/item1" if build.startswith("common") else "/item2"), "wrong key")
            build = "splitTrace" if build.endswith("Trace") else "split"
        else:
            require("key" not in r, "unexpected key")
        require(re.fullmatch("[0-9a-f]{64}", r["binary"]) and
                hashes.setdefault(build, r["binary"]) == r["binary"], "changed build")
        require(len(set(hashes.values())) == len(hashes), "repeated binary")
        require(r["drained"] is True and min(r[k] for k in ("before_kib", "after_kib", "hz", "ticks")) > 0,
                "incomplete trial")
        clocks = [r[k] for k in ("burst", "last", "awake", "start", "end", "finish")]
        require(all(type(x) is int and x > 0 for x in clocks) and clocks == sorted(clocks), "client order")
        if not immediate:
            require(r["awake"] - r["last"] >= round(base.PARTED * 1e9), "short pause")
        if build in ("trace", "splitTrace"):
            phases(r)
        else:
            require(not r["events"], "unexpected trace")


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as stream:
        return [json.loads(line) for line in stream]


def report(rows):
    arms = KEYS if rows[0]["arm"] in KEYS else ARMS
    for arm in arms:
        group = [r for r in rows if r["arm"] == arm]
        times = [elapsed(r) for r in group]
        print(arm, "median/max ms", round(median(times)/1e6, 3), round(max(times)/1e6, 3),
              "missed rounds", [r["round"] for r in group if not on_time(r)],
              "burst through drain median CPU ms", round(median(r["ticks"]*1000/r["hz"] for r in group), 2),
              "median PSS KiB before/after", *(median(r[k] for r in group) for k in ("before_kib", "after_kib")))
        print("  max wake beyond requested pause and connect ms",
              round(max(r["awake"] - r["last"] - (0 if r.get("immediate") else round(base.PARTED * 1e9))
                        for r in group)/1e6, 3), round(max(r["start"] - r["awake"] for r in group)/1e6, 3))
        if group[0]["events"]:
            windows = [phases(r) for r in group]
            print("  median fresh GET phases ms (pending in replies)",
                  {k: round(median(w[k] for w in windows)/(1 if k == "pending" else 1e6), 4)
                   for k in windows[0]})
    for a, b in (arms[:2], arms[2:]):
        x, y = ([elapsed(r) for r in rows if r["arm"] == arm] for arm in (a, b))
        print(b, "faster in", sum(t < u for t, u in zip(y, x)), "of", len(x))


if __name__ == "__main__":
    hashes = {}
    for case in CASES:
        path = (Path(sys.argv[1]) / f"{case}.jsonl" if sys.argv[1:]
                else Path(__file__).with_name(f"{case}.jsonl.gz"))
        rows = read(path)
        check(rows, case, hashes)
        print(case)
        report(rows)
