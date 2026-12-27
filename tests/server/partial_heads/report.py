"""Replay observations and compare each alternative to both stock launches."""
import argparse
from math import isfinite
from pathlib import Path
import re
from statistics import median

from ..slow_replies.dispatch.report import read, require
from .observe import CASES
from .run import ARMS, COUNT, PAUSE, PEERS, PIECES, PIN, POLICIES, SAMPLES, schedule


TIMED = ("fragments", "prompt", "fragments-apart", "prompt-apart")


def archive(root=None):
    return {name: read(root / (name + ".jsonl") if root else Path(__file__).with_name(name + ".jsonl.gz"))
            for name in ("observe", *TIMED)}


def check_cuts(row):
    pieces = CASES[row["case"]]
    policy = row["policy"]
    previous = until = 0
    require(len(row["events"]) == len(pieces), "missing suspension")
    for part, event in zip(pieces, row["events"], strict=True):
        require(all(type(n) is int and n >= 0 for n in event), "native observation")
        old, n, source, cap, copied, heap, calls, _, before, after = event
        require(old == previous and n == old + len(part) and n <= source, "prefix length")
        transfer = policy == "move" or (policy == "bounded" and source <= max(64, 2*n))
        require((cap, copied) == ((source, 0) if transfer else (max(64, n), n)), "handoff")
        require((heap > 0) == (calls > 0), "allocation")
        # The first pipeline visit finishes an earlier GET before the
        # deadline for this head is established. Subsequent visits start
        # after the listener credits its worker delay.
        require(0 < before <= after and before >= until, "clock order")
        if old or row["case"] != "pipeline":
            require(before == after, "deadline changed during visit")
        previous, until = n, after
    require(row["checked_bytes"] == previous, "checked length")


def check(series):
    builds = {}

    def identity(row, key, field="binary"):
        value = row[field]
        require(row["pin"] == PIN, "environment")
        require(re.fullmatch("[0-9a-f]{64}", value) and builds.setdefault(key, value) == value,
                "binary identity")

    expected = [(p, c) for p in POLICIES for c in CASES]
    require([(r["policy"], r["case"]) for r in series["observe"]] == expected, "trace cases")
    for r in series["observe"]:
        identity(r, ("trace", r["policy"]))
        require(r["cpus"] == [0, 1], "trace placement")
        check_cuts(r)
    prior = 0
    for name in TIMED:
        case, _, apart = name.partition("-")
        rows = series[name]
        require([(r["round"], r["arm"]) for r in rows] == list(schedule(ARMS)), "order")
        for r in rows:
            identity(r, "copy" if r["arm"] == "repeat" else r["arm"])
            require(prior < r["begin"] < r["finish"] and r["case"] == case, "launch")
            placement = (r["cpus"], r.get("server_cpus"))
            require(placement == (([0], [1]) if apart else ([0, 1], None)), "placement")
            prior = r["finish"]
            if case == "prompt":
                identity(r, "client", "load")
                require(r["requests"] == COUNT and 0 <= r["dials"] <= COUNT, "GET count")
                require(0 < r["p50_us"] <= r["p99_us"] and isfinite(r["p99_us"]) and
                        min(r["cpu_ns"], r["wall_ns"], r["end_kib"]) > 0, "cost")
            else:
                require(r["peers"] == PEERS and r["bytes"] == sum(map(len, PIECES)) and
                        r["replies"] == 2*PEERS + len(PIECES), "paired replies")
                require(len(r["periods"]) == len(PIECES) and len(r["pss_kib"]) == len(SAMPLES)+2
                        and min(r["pss_kib"]) > 0 and 0 < r["partial_ns"] <= r["cpu_ns"], "samples")
                for send, probe, pause in r["periods"]:
                    require(send > 0 and 0 < probe < 10**9 and pause >= PAUSE*10**9, "probe")
    require(len(set(builds.values())) == 7, "distinct builds")


def metrics(row):
    if row["case"] == "prompt":
        return dict(cpu_us=row["cpu_ns"]/COUNT/1000, p99_us=row["p99_us"],
                    rate=COUNT*1e9/row["wall_ns"], pss=row["end_kib"])
    _, first, small, large, final = row["pss_kib"]
    return dict(cpu_us=row["cpu_ns"]/row["replies"]/1000, partial_ms=row["partial_ns"]/1e6,
                first=first, small=small, large=large, final=final,
                fanout_ms=sum(p[0] for p in row["periods"])/1e6,
                probe_ms=max(p[1] for p in row["periods"])/1e6)


def report(series):
    check(series)
    for row in series["observe"]:
        events = row["events"]
        print(row["policy"], row["case"], "last cap", events[-1][3], "copied, heap, calls, copies",
              *[sum(e[i] for e in events) for i in range(4, 8)])
    for case in TIMED:
        groups = {a: [metrics(r) for r in series[case] if r["arm"] == a] for a in ARMS}
        for a in ("copy", "repeat", "move", "bounded"):
            rows = groups[a]
            print(case, a, {k: round(median(v[k] for v in rows), 3) for k in rows[0]})
            if a in ("move", "bounded"):
                pairs = list(zip(rows, groups["copy"], groups["repeat"], strict=True))
                print("  lower/higher than both", {k: (sum(x[k] < min(y[k], z[k]) for x, y, z in pairs),
                                                       sum(x[k] > max(y[k], z[k]) for x, y, z in pairs))
                                                 for k in rows[0]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    report(archive(parser.parse_args().root))
