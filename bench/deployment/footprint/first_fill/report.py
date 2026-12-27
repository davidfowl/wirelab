"""Recount AOT allocation and process memory separately, with the original paired gates."""
from pathlib import Path
import re
from statistics import median
import sys
from unittest.mock import patch

from ..conserve.report import active, decision, ratio, read, REQUESTS, verify
from ..conserve.run import PEERS, WAVES
from ..report import require
from .run import ARMS, BUILDS, schedule

HERE = Path(__file__).parent


def check(pins, rows, probe, seen=None, *, nginx=False):
    files = {f"{arm}/{file}" for arm in BUILDS for file in ("Store", "Probe", "jit/Http11.dll")}
    if nginx:
        files.add("nginx")
    require(set(pins) == files | {"client"} and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifact list")
    result = {}
    if seen is None:
        seen = set()
    for row, key in zip(rows, schedule(probe, nginx=nginx), strict=True):
        batch, lanes, arm = key
        require("failed" not in row and (row["batch"], row["senders"], row["server"]) == key, "order")
        build = "stock" if arm == "repeat" else arm
        file = "Probe" if probe else "Store"
        host = "nginx" if arm == "nginx" else f"{build}/{file}"
        processes = 5 if arm == "nginx" else 1
        require(row["processes"] == processes and row["binary"] == pins[host], "host")
        require(row["warm_peers"] == row["end_peers"] == PEERS and
                max(row["peak_waiters"]) <= lanes and row["client_cpu_ns"] > 0, "workload")
        for phase in ("idle", "warm", "end"):
            p = row[phase]
            require(set(p) == {"Pss", "Pss_File", "Pss_Anon", "Pss_Shmem"} and
                    all(type(v) is int and v >= 0 for v in p.values()) and
                    0 <= 2 * p["Pss"] - sum(p.values()) < 3 * processes, "memory counters")
        sample = dict(row, clients=PEERS, status="ok", samples_kib=[],
                      **{k + "_kib": row[k]["Pss"] for k in ("idle", "warm", "end")})
        with patch.object(active, "WAVES", WAVES):
            active.check(sample)
        waves = tuple(row["wave_ns"])
        require(waves not in seen, "duplicate wave sequence")
        seen.add(waves)
        if probe:
            require(row["config"] == {"GCConserveMem": "0"} and "maps" not in row, "GC configuration")
            first, last = row["first"], row["last"]
            require(0 < first["allocated"] < last["allocated"] and
                    len(first["collections"]) == len(last["collections"]) == 3 and
                    all(0 <= a <= b for a, b in zip(first["collections"], last["collections"])), "GC counters")
        else:
            require(not {"first", "last", "config"} & row.keys() and
                    all(type(v) is int and v >= 0 for v in row["maps"].values()) and
                    sum(row["maps"].values()) > 0, "instrumented timing")
        result[key] = row
    return result


def metrics(r):
    return [*(r[k]["Pss"]/1024 for k in ("idle", "warm", "end")), r["end"]["Pss_Anon"]/1024,
            r["cpu_ns"]/REQUESTS/1000, r["client_cpu_ns"]/REQUESTS/1000, REQUESTS * 1e9/r["wall_ns"],
            *(r[k + "_us"][1]/1000 for k in ("dispatch", "exchange", "release"))]


def captures(folder, *, nginx=False):
    pins, trials = read(folder / "trials.jsonl")
    extra, probes = read(folder / "probe.jsonl")
    require(pins == extra, "different artifacts")
    seen = set()
    return check(pins, trials, False, seen, nginx=nginx), check(pins, probes, True, seen, nginx=nginx)


def compare(rows, gc):
    groups = []
    for lanes in (4, PEERS):
        print("senders", lanes, "idle/warm/end/anon MiB, server/client CPU µs/GET, GET/s, p99 ms dispatch/exchange/release")
        pairs = [[rows[n, lanes, arm] for arm in ARMS] for n in range(1, 7)]
        for arm, launches in zip(ARMS, zip(*pairs)):
            print(arm, *(round(median(v), 2) for v in zip(*map(metrics, launches))))
        records = [[r["cpu_ns"] for r in group] + [r["end"]["Pss"] for r in group] for group in pairs]
        groups.append(records)
        print("CPU and memory gates", *decision(records))
        for label, get in (("CPU", lambda r: r["cpu_ns"]), ("PSS", lambda r: r["end"]["Pss"]),
                           ("release p99", lambda r: r["release_us"][1])):
            triples = [[get(r) for r in group] for group in pairs]
            deltas = [100 * float(ratio(t) - 1) for t in triples]
            print(label, "paired %", [round(x, 2) for x in deltas], "median", round(median(deltas), 2),
                  "below both", sum(c < min(a, b) for a, c, b in triples),
                  "above both", sum(c > max(a, b) for a, c, b in triples),
                  "max stock gap %", round(max(200*abs(a-b)/(a+b) for a, _, b in triples), 2))
        for n in (1, 2):
            for arm in BUILDS:
                r = gc[n, lanes, arm]
                a, b = r["first"], r["last"]
                print(n, arm, "B/GET", round((b["allocated"]-a["allocated"])/REQUESTS, 2),
                      "collections", [j-i for i, j in zip(a["collections"], b["collections"])])
    verify(groups)


def report(folder):
    compare(*captures(folder))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
