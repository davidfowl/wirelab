"""Validate observations before comparing the same six launch orders."""
from fractions import Fraction
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from bench.scale.active import report as active
from ..report import require
from .run import AOT, PEERS, WAVES, schedule

HERE = Path(__file__).parent
REQUESTS = WAVES * PEERS


def read(file):
    with file.open() as stream:
        pins = json.loads(next(stream))
        return pins, list(map(json.loads, stream))


def check(pins, rows, probe):
    require(set(pins) == {"Store", "Probe", "origin", "client", "nginx"} and
            len(set(pins.values())) == len(pins) and
            all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifact list")
    result = {}
    for row, key in zip(rows, schedule(probe), strict=True):
        batch, lanes, arm = key
        require("failed" not in row and (row["batch"], row["senders"], row["server"]) == key, "launch order")
        exe = {"nginx": "nginx", "Go": "origin"}.get(arm, "Probe" if probe else "Store")
        require(row["binary"] == pins[exe] and row["processes"] == (5 if arm == "nginx" else 1), "host")
        require(row["warm_peers"] == row["end_peers"] == PEERS and
                max(row["peak_waiters"]) <= lanes and row["client_cpu_ns"] > 0, "workload")
        for phase in ("idle", "warm", "end"):
            p = row[phase]
            require(set(p) == {"Pss", "Pss_File", "Pss_Anon", "Pss_Shmem"} and
                    all(type(v) is int and v >= 0 for v in p.values()) and
                    0 <= 2 * p["Pss"] - sum(p.values()) < 3 * row["processes"], "memory counters")
        sample = dict(row, clients=PEERS, status="ok", samples_kib=[],
                      **{k + "_kib": row[k]["Pss"] for k in ("idle", "warm", "end")})
        with patch.object(active, "WAVES", WAVES):
            active.check(sample)
        if probe:
            require(row["config"] == {"GCConserveMem": "9" if arm == "conserve" else "0"}
                    and "maps" not in row, "collector setting")
            first, last = row["first"], row["last"]
            require(0 < first["allocated"] < last["allocated"] and
                    len(first["collections"]) == len(last["collections"]) == 3 and
                    all(0 <= a <= b for a, b in zip(first["collections"], last["collections"])), "GC counters")
        else:
            require(not {"first", "last", "config"} & row.keys() and
                    all(type(v) is int and v >= 0 for v in row["maps"].values())
                    and sum(row["maps"].values()) > 0, "instrumented timing")
        result[key] = row
    return result


def ratio(triple):
    a, c, b = triple
    return Fraction(2 * c) / (a + b)


def decision(records):
    return (median(ratio(row[:3]) for row in records) <= 1,
            all(c < min(a, b) for _, _, _, a, c, b in records))


def verify(groups):
    data = "".join(" ".join(map(str, row)) + "\n" for records in groups for row in records)
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Gates.lean"],
                                     text=True, input=data, timeout=90).splitlines()
    expected = [" ".join(str(b).lower() for b in decision(records)) for records in groups]
    require(actual == expected, "Lean and Python disagreed")


def report(folder):
    pins, trials = read(folder / "trials.jsonl")
    extra, probes = read(folder / "probe.jsonl")
    require(pins == extra, "different artifact lists")
    rows, gc = check(pins, trials, False), check(pins, probes, True)
    groups = []
    for lanes in (4, PEERS):
        print("senders", lanes, "idle/warm/end/anon KiB, CPU us/GET server/client, GET/s, p99 us dispatch/exchange/release")
        for arm in (*AOT, "Go", "nginx"):
            samples = [rows[n, lanes, arm] for n in range(1, 7)]
            def values(r):
                return [r[k]["Pss"] for k in ("idle", "warm", "end")] + [
                    r["end"]["Pss_Anon"], r["cpu_ns"]/REQUESTS/1000, r["client_cpu_ns"]/REQUESTS/1000,
                    REQUESTS * 1e9 / r["wall_ns"], r["dispatch_us"][1], r["exchange_us"][1], r["release_us"][1]]
            print(arm, *(round(median(v), 2) for v in zip(*map(values, samples))))
        pairs = [[rows[n, lanes, arm] for arm in AOT] for n in range(1, 7)]
        records = [[r["cpu_ns"] for r in group] + [r["end"]["Pss"] for r in group] for group in pairs]
        groups.append(records)
        print("CPU and memory gates", *decision(records))
        for label, get in (("CPU", lambda r: r["cpu_ns"]), ("PSS", lambda r: r["end"]["Pss"]),
                           ("release p99", lambda r: r["release_us"][1])):
            triples = [[get(r) for r in group] for group in pairs]
            deltas = [float(ratio(t) - 1) * 100 for t in triples]
            print(label, "paired %", [round(x, 2) for x in deltas], "median", round(median(deltas), 2),
                  "below both", sum(c < min(a, b) for a, c, b in triples),
                  "above both", sum(c > max(a, b) for a, c, b in triples))
        for ref in ("Go", "nginx"):
            for arm in AOT:
                comparisons = [(rows[n, lanes, arm], rows[n, lanes, ref]) for n in range(1, 7)]
                print(arm, "below", ref, "idle, end, growth, CPU",
                      *(sum(get(x) < get(y) for x, y in comparisons) for get in (
                          lambda r: r["idle"]["Pss"], lambda r: r["end"]["Pss"],
                          lambda r: r["end"]["Pss"] - r["idle"]["Pss"], lambda r: r["cpu_ns"])))
        for n in (1, 2):
            for arm in AOT[:2]:
                r = gc[n, lanes, arm]
                a, b = r["first"], r["last"]
                print(n, arm, "B/GET", round((b["allocated"]-a["allocated"])/REQUESTS, 2),
                      "collections", [j-i for i,j in zip(a["collections"], b["collections"])])
    verify(groups)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
