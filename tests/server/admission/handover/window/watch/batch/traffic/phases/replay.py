"""Validate clock boundaries separately from the order of watcher events."""
from pathlib import Path
from statistics import median
import subprocess
import sys

from ...replay import sockets
from .. import replay as traffic
from ..run import CAPACITY, CASES, CYCLES, DRAIN, MS, require, rest
from . import held
from .run import pairs, schedule

HERE = Path(__file__).parent


def stages(first):
    order = ("restore", "reuse") if first else ("reuse", "restore")
    return ("start", "send", "settle", *order, "end")


def costs(row, *, short=False):
    names = stages(row["restore_first"])
    totals = [row["pid_cpu_ns"], row["client_ns"], row["elapsed_ns"]]
    require(all(type(n) is int and n > 0 for n in totals), "process totals")
    previous = [0, 0, 0]
    result = {k: 0 for k in names[:-1]}
    for j, w in enumerate(row["waves"]):
        marks = w["marks"]
        require(set(marks) == set(names), "phase names")
        for key in names:
            point = marks[key]
            require(len(point) == 3 and all(type(n) is int and a <= n <= b
                    for a, n, b in zip(previous, point, totals)), "phase clocks")
            previous = point
        def wall(key):
            return marks[key][2]

        pause = rest(row["block"] if short else j // len(CASES), True) * MS
        require(wall("start") + pause <= wall("send") <= w["start"], "idle interval")
        last = max([end for _, _, end in w["stamps"]] + [w["departure"][1] if w["departure"] else 0])
        require(w["start"] + last <= wall("settle") <= w["start"] + w["scan"] - DRAIN * MS,
                "reply outside pressure interval")
        require(w["start"] + w["scan"] <= wall(names[3]) <= wall("end") <= w["start"] + w["end"],
                "reuse outside interval")
        for a, b in zip(names, names[1:]):
            cpu = marks[b][0] - marks[a][0]
            # Pinned to one CPU. The process and wall samples are not
            # atomic. Flag discrepancies over one millisecond for review.
            require(cpu <= wall(b) - wall(a) + MS, "CPU exceeds elapsed interval")
            result[a] += cpu
    result["other"] = totals[0] - sum(result.values())
    require(result["other"] >= 0 and result["reuse"] > 0, "invalid CPU balance")
    return result


def series(rows, builds, *, short=False):
    repeats = 1 if short else CYCLES
    points = []
    for r, (block, policy, first) in zip(rows, pairs() if short else schedule(), strict=True):
        traffic.check_build(r, policy, builds)
        require(r["block"] == block and r["restore_first"] is first, "launch order")
        require(len(r["pss_kib"]) == repeats + 1 and min(r["pss_kib"]) > 0 and r["peak_kib"] > 0,
                "missing memory measurement")
        for w, expected in zip(r["waves"], CASES * repeats, strict=True):
            points.append(traffic.wave(w, expected, policy == "wide"))
        costs(r, short=short)
    require(len(set(builds.values())) == 2, "same build")
    return points


def history(r, slots, waiting):
    sockets(r, slots, waiting)
    require(len(r["closed"]) == waiting, "wrong retirements")
    names, places = [], {"retire": [], "accept": []}
    previous = 0
    for kind, place, stamp in r["events"]:
        require(kind in places and type(place) is int and 0 <= place < slots, "invalid slot event")
        require(type(stamp) is int and stamp > previous, "unordered events")
        previous = stamp
        places[kind].append(place)
        names.append("R" if kind == "retire" else "A")
    require(len(places["retire"]) == waiting and places["retire"] == places["accept"], "slot mismatch")
    owners = r["owners"]
    require(sorted(owners) == list(range(slots)), "owner mapping")
    require([owners[i] for i in r["closed"]] == places["retire"], "retirement order")
    return waiting, "".join(names)


def lean(events):
    subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Order.lean",
                    *(str(x) for pair in events for x in pair)], check=True, capture_output=True)


def check_held(rows, builds):
    for i, (row, name) in enumerate(zip(rows, held.ORDER, strict=True)):
        traffic.check_build(row, name, builds)
        require(row["block"] == i // 2 and row["peak_kib"] > 0, "wrong block or missing peak")
        levels = (n for triple in held.schedule(row["block"]) for n in triple)
        for s, expected in zip(row["samples"], levels, strict=True):
            require(s["held"] == expected and s["replies"] == held.ROUNDS * held.ACTIVE, "occupancy workload")
            require(all(type(s[k]) is int and s[k] > 0 for k in
                        ("elapsed_ns", "client_ns", "server_ns", "pss_kib")), "missing interval cost")


def report_held(rows):
    for name in ("current", "wide"):
        group = [r for r in rows if r["policy"] == name]
        triples = []
        for row in group:
            samples = row["samples"]
            for j in range(0, len(samples), 3):
                triples.append({s["held"]: s["server_ns"]/s["replies"]/1000 for s in samples[j:j+3]})
        print(name, "median server µs/GET for held", held.LEVELS,
              *(round(median(t[n] for t in triples), 2) for n in held.LEVELS),
              "last slot more expensive in", sum(t[CAPACITY] > t[CAPACITY-1] for t in triples),
              "of", len(triples))


def review(path):
    from .trace import CASES as bursts
    rows = traffic.read(path / "phases.jsonl")
    short = traffic.read(path / "short.jsonl")
    builds = {}
    traffic.lean(series(rows, builds) + series(short, builds, short=True))
    events = []
    for r, point in zip(traffic.read(path / "order.jsonl"), bursts, strict=True):
        digest = r["sha256"]
        require(len(bytes.fromhex(digest)) == 32 and builds.setdefault("trace", digest) == digest,
                "changed diagnostic")
        events.append(history(r, *point))
    require(len(set(builds.values())) == 3, "diagnostic must be separate")
    lean(events)
    control = traffic.read(path / "held.jsonl")
    check_held(control, builds)
    return rows, short, events, control


def summarize(rows, short):
    for policy in ("current", "wide"):
        group = [row for row in rows if row["policy"] == policy]
        waves = [w for row in group for w in row["waves"]]
        count = sum(w["reused"] + w["extra"] + len(w["stamps"]) for w in waves)
        cpu = sum(row["pid_cpu_ns"] for row in group)
        reuse = sum(costs(row, short=short)["reuse"] for row in group)
        wait = max(end - begin for w in waves for begin, _, end in w["stamps"])
        pss = [p for row in group for p in row["pss_kib"]]
        # No-pressure waves have exactly the same work on both servers.
        baseline = []
        for row in group:
            after = "end" if row["restore_first"] else "restore"
            for w in row["waves"]:
                if not w["stamps"]:
                    m = w["marks"]
                    baseline.append((m[after][0] - m["reuse"][0]) / w["reused"] / 1000)
        print("short" if short else "long", policy, count, "GETs", round(cpu/count/1000, 2),
              "µs/GET, CPU during reuse %", round(100*reuse/cpu, 1), "max ms", round(wait/MS, 2),
              "PSS KiB", min(pss), max(pss), "no arrivals µs/reuse min, median, max",
              *(round(n, 2) for n in (min(baseline), median(baseline), max(baseline))))


def report(rows, short, events, control):
    report_held(control)
    summarize(rows, False)
    summarize(short, True)
    print("successful retire/accept pairs per burst", [n for n, _ in events])
    print("block policy first | server ms idle pressure settle reuse restore other | µs/GET µs/reuse GET/s worst ms")
    for row in rows:
        parts = costs(row)
        waves = row["waves"]
        count = sum(w["reused"] + w["extra"] + len(w["stamps"]) for w in waves)
        reuse = sum(w["reused"] for w in waves)
        worst = max(end - begin for w in waves for begin, _, end in w["stamps"])
        print(row["block"], row["policy"], stages(row["restore_first"])[3],
              *(round(parts[k]/MS, 2) for k in ("start", "send", "settle", "reuse", "restore", "other")),
              round(row["pid_cpu_ns"]/count/1000, 2), round(parts["reuse"]/reuse/1000, 2),
              round(count*1e9/row["elapsed_ns"]), round(worst/MS, 2))

    for first in (False, True):
        selected = [r for r in short if r["restore_first"] is first]
        pairs_by_cycle = [{r["policy"]: r for r in selected if r["block"] == j} for j in range(CYCLES)]
        print("short pairs", stages(first)[3])
        for metric in ("total", "send", "reuse", "restore"):
            def value(row):
                if metric == "total":
                    return row["pid_cpu_ns"] / (len(CASES)*CAPACITY + sum(p[0] for p in CASES)) / 1000
                return costs(row, short=True)[metric] / MS
            cur, wide = ([value(pair[p]) for pair in pairs_by_cycle] for p in ("current", "wide"))
            print(metric, "mean µs per GET for total or ms/cycle for phases",
                  *(round(sum(xs)/len(xs), 2) for xs in (cur, wide)),
                  "refill lower in", sum(a > b for a, b in zip(cur, wide, strict=True)), "of", CYCLES)


if __name__ == "__main__":
    report(*review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
