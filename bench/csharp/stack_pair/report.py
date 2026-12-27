"""Verify the comparison, then replay every CPU decision in Lean."""
from fractions import Fraction
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from bench.scale.kestrel.dated.report import gates, require, positive
from .run import plan, CLIENT, CASES, MODES, SHAPES

HERE = Path(__file__).resolve().parent
RULE = HERE.parents[1] / "scale/kestrel/fields/replies/Separation.lean"


def replay(rows):
    seen, table, ids = set(), {}, None
    for key, row in zip(plan(), rows, strict=True):
        require((row["trial"], row["shape"], row["copy"], row["mode"]) == key, "order")
        if ids is None:
            ids = row["ids"]
            require(set(ids) == {"stock", "stack", "client", "Store.dll", "Store.deps.json",
                                 "Store.runtimeconfig.json"} and ids["client"] == CLIENT and
                    ids["stack"] != ids["stock"] and all(re.fullmatch("[a-f0-9]{64}", h)
                                                       for h in ids.values()), "build")
        require(row["ids"] == ids, "changed build")
        _, connections, warm, count = CASES[key[1]]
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
        cpu, client = row["server"]["cpu_ns"], row["client"]["cpu_ns"]
        sample = (cpu, client, wall)
        require(sample not in seen, "duplicate process")
        seen.add(sample)
        table[key] = dict(ns=cpu, cpu=cpu / count / 1000, client=client / count / 1000,
                          rate=count * 1e9 / wall, p50=row["p50_us"], p99=row["p99_us"],
                          before=pss[0] / 1024, peak=max(pss) / 1024, after=pss[-1] / 1024,
                          waiting=sum(row["client"]["wait_ns"].values()) / count / 1000)
    return table


def compare(table):
    args, expected = [], []
    for shape in SHAPES:
        for mode in MODES:
            rows = [r for (_, s, _, m), r in table.items() if s == shape and mode == m]
            print(shape, mode, {k: round(median(r[k] for r in rows), 3) for k in rows[0] if k != "ns"})
        ratios, wins, lower = [], 0, 0
        for trial in range(1, 7):
            stock, stack = [[table[trial, shape, i, mode]["ns"] for i in (1, 2)] for mode in MODES]
            ratios.extend(Fraction(c, b) for c, b in zip(stack, stock, strict=True))
            win = gates(stack, stock)
            wins += win
            lower += max(stack) < min(stock)
            args.append(",".join(map(str, stack + stock)))
            expected.append(str(win).lower())
        print("CPU paired change %", [round(float(100 * (f(ratios) - 1)), 2)
                                     for f in (min, median, max)], "lower", lower, "gate", wins)
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", RULE, *args],
                                     text=True, timeout=90)
    require(actual.splitlines() == expected, "CPU predicate")


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl"
    compare(replay(map(json.loads, path.read_text().splitlines())))
