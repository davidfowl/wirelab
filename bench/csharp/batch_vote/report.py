"""Verify the comparison, then replay every CPU decision in Lean."""
from fractions import Fraction
import gzip
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from bench.scale.kestrel.dated.report import gates, require, positive
from . import control
from .run import plan, CLIENT, LOADS, ARMS

HERE = Path(__file__).resolve().parent
RULE = HERE.parents[1] / "scale/kestrel/fields/replies/Separation.lean"


def controls(dispatch, evidence, ids):
    stalled = control.check(dispatch)
    for row in dispatch:
        require(ids[row["arm"]] == row["library"], "wrong dispatch library")
    require(evidence["mask"] in {7, 11, 13, 14, 15} and
            1 == evidence["inline"] < evidence["batch"] <= 256 and
            0 <= evidence["ticks"] <= evidence["limit"] == 200000 and
            evidence["replies"] == LOADS["compute"][-1] and
            re.fullmatch("[a-f0-9]{64}", evidence["library"]) and
            evidence["library"] not in ids.values(), "early handoff")
    return stalled


def replay(rows):
    seen, table, ids = set(), {}, None
    for key, row in zip(plan(), rows, strict=True):
        require((row["trial"], row["shape"], row["copy"], row["arm"]) == key, "order")
        if ids is None:
            ids = row["ids"]
            require(set(ids) == {"stock", "vote", "client", "Store.dll", "Store.deps.json",
                                 "Store.runtimeconfig.json", "controlStore.dll",
                                 "controlStore.deps.json", "controlStore.runtimeconfig.json"} and
                    ids["client"] == CLIENT and
                    ids["Store.dll"] != ids["controlStore.dll"] and
                    ids["vote"] != ids["stock"] and all(re.fullmatch("[a-f0-9]{64}", h)
                                                       for h in ids.values()), "build")
        require(row["ids"] == ids, "changed build")
        _, connections, warm, count = LOADS[key[1]]
        require((row["warm"], row["requests"]) == (warm, count) and row["watch"] >= 2, "window")
        require(abs(row["dials"] * 100 - count) <= 99 * connections, "connection churn")
        wall = row["wall_ns"]
        require(positive(wall) and 0 < row["p50_us"] <= row["p99_us"] <= wall / 1000, "latency")
        pss = row["pss_kib"]
        require(len(pss) >= 2 and all(map(positive, pss)), "PSS")
        for side in ("server", "client"):
            clocks = row[side]
            require(positive(clocks["cpu_ns"]) and clocks["matched"] >= 1 and
                    sum(clocks["groups_ns"].values()) + clocks["residual_ns"] == clocks["cpu_ns"], side)
            for category in ("groups_ns", "wait_ns", "slices"):
                require(all(type(n) is int and n >= 0 for n in clocks[category].values()), category)
        cpu, client = row["server"]["cpu_ns"], row["client"]["cpu_ns"]
        sample = (cpu, client, wall)
        require(sample not in seen, "duplicate process")
        seen.add(sample)
        threads = row["server"]["groups_ns"]
        table[key] = dict(ns=cpu, cpu=cpu / count / 1000, client=client / count / 1000,
                          rate=count * 1e9 / wall, p50=row["p50_us"], p99=row["p99_us"],
                          before=pss[0] / 1024, peak=max(pss) / 1024, after=pss[-1] / 1024,
                          jit=threads.get("jit", 0) / count / 1000,
                          pool=threads.get("pool", 0) / count / 1000,
                          residual=row["server"]["residual_ns"] / count / 1000,
                          waiting=sum(row["client"]["wait_ns"].values()) / count / 1000)
    return table


def compare(table):
    args, expected = [], []
    for shape in LOADS:
        for arm in ARMS:
            rows = [r for (_, s, _, m), r in table.items() if s == shape and arm == m]
            print(shape, arm, {k: round(median(r[k] for r in rows), 3) for k in rows[0] if k != "ns"})
        ratios, wins, lower, wide = [], 0, 0, 0
        for trial in range(1, 7):
            stock, vote = [[table[trial, shape, i, arm]["ns"] for i in (1, 2)] for arm in ARMS]
            ratios.extend(Fraction(c, b) for c, b in zip(vote, stock, strict=True))
            win = gates(vote, stock)
            wins += win
            lower += max(vote) < min(stock)
            wide += max(stock) >= 2 * min(stock)
            args.append(",".join(map(str, vote + stock)))
            expected.append(str(win).lower())
        pct = [round(float(100 * (f(ratios) - 1)), 2) for f in (min, median, max)]
        print("CPU paired change %", pct, "lower", lower, "gate", wins, "stock spread >= low", wide)
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", RULE, *args],
                                     text=True, timeout=90)
    require(actual.splitlines() == expected, "CPU predicate")


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE
    with gzip.open(folder / "trials.jsonl.gz", "rt") as stream:
        rows = list(map(json.loads, stream))
    table = replay(rows)
    dispatch = list(map(json.loads, (folder / "dispatch.jsonl").read_text().splitlines()))
    evidence = json.loads((folder / "handoff.jsonl").read_text())
    print("probes stalled with standby disabled", controls(dispatch, evidence, rows[0]["ids"]))
    churn = sum(bool(r["server"]["added"] or r["server"]["lost"]) for r in rows)
    print("server thread changes", churn, "of", len(rows))
    matched = sum("watch" in r["server"]["groups_ns"] for r in rows)
    print("at least one matched HTTP watch thread", matched, "of", len(rows))
    jit = sum(r["server"]["groups_ns"].get("jit", 0) * 2 > r["server"]["cpu_ns"] for r in rows)
    print("over half measured server CPU in matched JIT threads", jit, "of", len(rows))
    selector = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Votes.lean"])
    require(selector == (folder / "selector.txt").read_bytes(), "selector")
    compare(table)
