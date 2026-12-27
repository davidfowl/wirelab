"""Replay the launch schedule, body counts, wait path and client/server clocks."""
import argparse
from pathlib import Path
import re
from statistics import median

from ...slow_replies.dispatch.report import read, require
from .run import ARMS, BATCH, LEADS, PARTS, PAUSE, PEERS, PIN, TARGET, cases

PLACEMENTS = {"shared": ([0, 1], [0, 1]), "apart": ([0], [1]), "trace": ([0, 1], [0, 1]),
              "shift": ([0, 1], [0, 1]), "setup": ([0, 1], [0, 1]), "setup-apart": ([0], [1])}


def archive(root=None):
    return {name: read(root / f"{name}.jsonl" if root else Path(__file__).with_name(f"{name}.jsonl.gz"))
            for name in PLACEMENTS}


def counts(row):
    events = row["events"]
    return dict(wait=sum(polls > 0 for _, polls, *_ in events),
                ready=sum(e[3] for e in events),
                parked=sum(e[4] > 0 for e in events),
                after_wait=sum(e[1] > 0 and e[4] > 0 for e in events))


def diagnostic(row, threshold=32768):
    size = len(LEADS[row["lead"]])
    require(len(row["events"]) == PEERS, "one observation per first reply")
    for n, polls, elapsed, ready, saved in row["events"]:
        require(n == size and all(type(v) is int and v >= 0 for v in (polls, elapsed, ready, saved)),
                "diagnostic reply")
        require(ready in (0, 1) and (not ready or polls) and (not polls or elapsed), "poll observation")
        if size < threshold:
            require(polls == elapsed == ready == 0, "wait below threshold")
        require(saved <= sum(map(len, PARTS)), "saved prefix")
    if size >= threshold:
        require(counts(row)["after_wait"] > 0, "no wait followed by a partial head")


def check_trial(row, placement):
    require((row["cpus"], row["server_cpus"]) == PLACEMENTS[placement], "affinity")
    require(row["pin"] == PIN and re.fullmatch("[0-9a-f]{64}", row["binary"]), "build")
    require(row["peers"] == PEERS == len(row["leads"]) and len(row["batches"]) == PEERS // BATCH,
            "first replies")
    require(len(row["intervals"]) == len(PARTS) - 1 and
            row["replies"] == 3*PEERS + PEERS//BATCH + len(PARTS) - 1, "reply count")
    require(len(row["memory"]) == 4 and min(row["memory"]) > 0, "PSS")
    require(0 < row["prefix_cpu"] and 0 < row["interval_cpu"] and
            row["prefix_cpu"] + row["interval_cpu"] <= row["cpu"], "server CPU")
    for i, (fanout, probe) in enumerate(row["batches"]):
        group = row["leads"][i*BATCH:(i+1)*BATCH]
        require(all(a > 0 and b > 0 for a, b in group) and
                sum(a+b for a, b in group) <= fanout, "batch time")
        require(0 < probe < TARGET, "initial probe")
    for fanout, probe, pause in row["intervals"]:
        require(fanout >= int(row["split"]) and pause >= PAUSE*10**9, "fragment pacing")
        require(0 < probe < TARGET, "later probe")
    require(sum(map(sum, row["batches"])) <= row["prefix_wall"] and
            row["prefix_wall"] + sum(map(sum, row["intervals"])) <= row["elapsed"] and
            0 < row["setup"] <= row["finish"] - row["begin"] - row["elapsed"], "client clock")
    require(("dials" in row) == placement.startswith("setup"), "setup diagnostic")
    if "dials" in row:
        require(len(row["dials"]) == PEERS+1 and min(row["dials"]) > 0 and
                sum(row["dials"]) <= row["setup"], "individual socket clocks")
    require(("events" in row) == (placement in ("trace", "shift")), "instrumentation")
    if placement in ("trace", "shift"):
        diagnostic(row, 32769 if placement == "shift" else 32768)


def check(data):
    builds = {}
    windows = []
    for name in PLACEMENTS:
        stop = 0
        rows = data[name]
        traced = name in ("trace", "shift")
        order = [(r["arm"], r["round"], r["lead"], r["split"]) for r in rows]
        require(order == list(cases(traced, name == "shift", name.startswith("setup"))), "schedule")
        for r in rows:
            require(stop < r["begin"] < r["finish"], "overlapping trials")
            stop = r["finish"]
            windows.append((r["begin"], stop))
            check_trial(r, name)
            key = (traced, "copy" if r["arm"] == "repeat" else r["arm"])
            require(builds.setdefault(key, r["binary"]) == r["binary"], "mismatched binary")
    windows.sort()
    require(all(a[1] < b[0] for a, b in zip(windows, windows[1:])), "parallel launches")
    require(len(set(builds.values())) == 7, "distinct builds")


def metrics(row):
    first = [x[1] for x in row["batches"]]
    later = [x[1] for x in row["intervals"]]
    return dict(cpu_us=row["cpu"]/row["replies"]/1000, prefix_cpu_ms=row["prefix_cpu"]/1e6,
                later_cpu_ms=row["interval_cpu"]/1e6, prefix_ms=row["prefix_wall"]/1e6,
                fanout_ms=sum(x[0] for x in row["intervals"])/1e6,
                initial_us=max(first)/1000, later_us=max(later)/1000,
                worst_us=max(first + later)/1000, pending_kib=row["memory"][2],
                final_kib=row["memory"][3], elapsed_ms=row["elapsed"]/1e6)


def summary(rows):
    print("launches, replies, probes, worst ms", len(rows), sum(r["replies"] for r in rows),
          sum(len(r["intervals"]) + len(r["batches"]) for r in rows),
          round(max(metrics(r)["worst_us"] for r in rows)/1000, 3))
    print("setup over one second", sum(r["setup"] > TARGET for r in rows))
    print("max setup, prefix and elapsed ms", *(round(max(r[k] for r in rows)/1e6, 3)
                                                 for k in ("setup", "prefix_wall", "elapsed")))
    for split in (False, True):
        arms = {a: [metrics(r) for r in rows if r["arm"] == a and r["split"] == split]
                for a in ARMS}
        for a, values in arms.items():
            pairs = list(zip(values, arms["copy"], arms["repeat"], strict=True))
            print(a, "split" if split else "whole", "median (lower, higher than both controls)")
            for k in ("cpu_us", "pending_kib", "worst_us", "fanout_ms", "prefix_ms"):
                print(" ", k, round(median(v[k] for v in values), 3),
                      (sum(x[k] < min(y[k], z[k]) for x, y, z in pairs),
                       sum(x[k] > max(y[k], z[k]) for x, y, z in pairs)))


def report(data):
    check(data)
    for row in data["trace"] + data["shift"]:
        print(row["lead"], row["arm"], counts(row))
    for name in ("setup", "setup-apart"):
        rows = data[name]
        slow = [(r["round"], r["arm"], i, round(t/1e6, 3))
                for r in rows for i, t in enumerate(r["dials"], 1) if t >= TARGET]
        print(name, "slow connections (round, arm, position, ms)", slow)
        print("max connect ms", round(max(max(r["dials"]) for r in rows)/1e6, 3),
              "max probe ms", round(max(metrics(r)["worst_us"] for r in rows)/1000, 3))
    for name in ("shared", "apart"):
        print(name)
        summary(data[name])
        for lead in LEADS:
            for split in (False, True):
                rows = [r for r in data[name] if r["lead"] == lead and r["split"] == split]
                groups = {arm: [metrics(r) for r in rows if r["arm"] == arm] for arm in ARMS}
                for arm, observations in groups.items():
                    print(name, lead, "split" if split else "whole", arm,
                          {k: round(median(x[k] for x in observations), 2) for k in observations[0]})
                    if arm in ("spare", "rounded"):
                        pairs = list(zip(observations, groups["copy"], groups["repeat"], strict=True))
                        print("  lower/higher than both",
                              {k: (sum(x[k] < min(y[k], z[k]) for x, y, z in pairs),
                                   sum(x[k] > max(y[k], z[k]) for x, y, z in pairs))
                               for k in ("cpu_us", "worst_us", "pending_kib")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    report(archive(parser.parse_args().root))
