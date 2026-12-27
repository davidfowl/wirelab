"""Replay each observer separately. Keep counter-free clocks in their own comparison."""
import json
from pathlib import Path
import re
import subprocess
import sys

from bench.scale.kestrel.dated.report import gates, positive, require
from .build import HERE
from .control import verify, KEYS
from .plain import ORDER
from .run import CLIENT, COUNT, SENDERS, SIZES, WARM, delta

READINGS = ("trials", "within", "two")
FILES = (*READINGS, "controls", "two-controls", "plain")


def load(folder=HERE):
    return {name: list(map(json.loads, (folder / (name + ".jsonl")).read_text().splitlines())) for name in FILES}


def metrics(row):
    require(row["driver"] == CLIENT and row["warm"] == WARM and row["requests"] == COUNT, "window")
    require(abs(100 * row["dials"] - COUNT) <= 99 * SENDERS, "connection count")
    require(positive(row["wall_ns"]) and 0 < row["p50_us"] <= row["p99_us"] <= row["wall_ns"] / 1000, "response bounds")
    pss = row["pss_kib"]
    require(len(pss) >= 2 and all(map(positive, pss)), "PSS")
    for label in ("server", "client"):
        clock = row[label]
        require(positive(clock["cpu_ns"]) and positive(clock["matched"]) and
                clock["cpu_ns"] == sum(clock["groups_ns"].values()) + clock["residual_ns"], label)
        for part in ("groups_ns", "wait_ns", "slices"):
            require(all(type(v) is int and v >= 0 for v in clock[part].values()), part)
    return [row["server"]["cpu_ns"] / COUNT / 1000, row["client"]["cpu_ns"] / COUNT / 1000,
            sum(row["client"]["wait_ns"].values()) / COUNT / 1000, COUNT * 1e9 / row["wall_ns"],
            row["p99_us"], pss[0], pss[-1]]


def replay(data):
    samples, decisions, builds, observed = [], [], {}, {}
    for name, rows in data.items():
        for row in rows:
            ids = row["ids"]
            names = ["stock", "two"] if name == "plain" else ["Http11.dll"]
            require(set(ids) == {"Store.dll", "Store.runtimeconfig.json", *names} and
                    all(re.fullmatch("[a-f0-9]{64}", h) for h in ids.values()), "manifest")
            require(builds.setdefault(name, ids) == ids, "changed binary")
    require(builds["controls"] == builds["trials"] and builds["two-controls"] == builds["two"], "probe")
    require(len({builds[k]["Store.dll"] for k in READINGS}) == 1 and
            builds["plain"]["Store.dll"] != builds["trials"]["Store.dll"], "hosts")
    require(len({builds[k]["Http11.dll"] for k in READINGS} | {builds["plain"][k] for k in ORDER}) == 5,
            "library identity")

    def add(counts, initial=1, valid=True):
        samples.append(",".join(str(counts[k]) for k in KEYS) + "," + str(initial))
        decisions.append(str(valid).lower())

    for group in ("controls", "two-controls"):
        for omit, row in zip((False, True), data[group], strict=True):
            require(row["omit"] is omit, "observer mode")
            verify(row)
            add(row["counters"], valid=not omit)
    for name in READINGS:
        for size, row in zip(SIZES, data[name], strict=True):
            counts = delta(row)
            require(("switch" in counts) == (name == "within") and row["bytes"] == size, "observer")
            add(row["start"])
            add(row["end"])
            add(counts, initial=0)
            observed[name, size] = counts, metrics(row)
    for i, (arm, row) in enumerate(zip(ORDER, data["plain"], strict=True)):
        require((row["index"], row["arm"], row["bytes"]) == (i, arm, 65536) and row["watch"] >= 2, "order")
        observed["plain", i] = arm, metrics(row)
    return samples, decisions, observed


def report(data):
    args, expected, table = replay(data)
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Bound.lean", *args],
                                     text=True, timeout=120)
    require(result.splitlines() == expected, "Lean observer")
    print(len(expected), "decisions including", expected.count("false"), "altered")
    print("Server CPU, client CPU, client runnable wait (µs/GET), GET/s, p99 µs, PSS before/after KiB")
    for key, (detail, stats) in table.items():
        print(*key, detail, [round(m, 2) for m in stats])
    series = [[r["server"]["cpu_ns"] for r in data["plain"] if r["arm"] == arm] for arm in ("stock", "two")]
    print("CPU gate for two opposing pairs", gates(series[1], series[0]))


if __name__ == "__main__":
    report(load(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
