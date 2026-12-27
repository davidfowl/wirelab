"""Validate complete paired captures before comparing bytes and process CPU."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import re
from statistics import median
from unittest.mock import patch

from bench.scale.active import report as active
from bench.scale.idle.report import require
from bench.scale.requests import report as requests
from ..methods.report import PINS, expected
from ..report import SIZE, SPARE, WAVES as GRAPH_WAVES, check_graph
from . import allocated, heap, sockets, timing, warm

HERE = Path(__file__).parent


def read(folder, name):
    path = folder / (name + ".jsonl")
    if not path.is_file():
        path = path.with_suffix(".jsonl.gz")
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as stream:
        return [json.loads(line) for line in stream]


def identity(row):
    ids = tuple(row[k] for k in ("library", "app", "client", "config"))
    require(all(re.fullmatch("[0-9a-f]{64}", value) for value in ids), "invalid digest")
    return ids


def check_heap(rows):
    ids = {}
    for r, key in zip(rows, heap.schedule(), strict=True):
        batch, phase, arm = key
        require((r["batch"], r["phase"], r["arm"]) == key, "heap schedule")
        require(ids.setdefault(arm, identity(r)) == identity(r), "build changed")
        require(r["watcher"] is True and r["checked"] == SIZE * GRAPH_WAVES, "incomplete traffic")
        check_graph(r)
        fields = {"ready_kib", "open_kib"}
        if phase == "closed":
            fields.add("closed_kib")
        require({k for k in r if k.endswith("_kib")} == fields
                and all(type(r[k]) is int and r[k] > 0 for k in fields), "phase PSS")
        peers = SIZE if phase == "open" else 0
        for field in ("before", "between", "after"):
            sockets.check(r[field], peers)
        owners = r["owners"]
        require(all(type(v) is int and v >= 0 for v in owners.values()), "owner counts")
        require(owners["wires"] == peers == r["groups"].get("wire", {}).get("Count", 0)
                and r["groups"]["slots"]["Count"] == SIZE + SPARE, "connection ownership")
        require(owners["sockets"] - owners["disposed"] == peers + 1, "socket disposal")
        require(owners["pooled"] == owners["buffers"] == r["groups"]["arrays8216"]["Count"]
                and not any(owners[k] for k in ("splitLines", "inputs", "outputs", "receiveInputs", "other")),
                "8 KiB buffer ownership")

        chain = expected(PINS[1], phase)
        if arm == "split" and peers:
            chain["Serve"] = (88, "ConnectionSlot", SIZE)
        seen = {m["Name"]: (m["Size"], m["Next"], m["Count"]) for m in r["methods"]}
        require(len(seen) == len(r["methods"]) and seen == chain, "wait chain")
        histogram = Counter()
        for size, _, count in chain.values():
            histogram[size] += count
        for size in (88, 96, 104, 112, 128, 160, 448):
            require(r["continuations"].get(str(size), 0) == histogram[size], "GC graph disagrees")
    require(ids["stock"][0] != ids["split"][0] and ids["stock"][2:] == ids["split"][2:],
            "expected two libraries, one driver and one runtime configuration")
    return ids


def check_timing(rows, ids, *, longer=False):
    schedule = [(n, case, name, i) for n, case, name in timing.launches()
                for i in range(1, timing.COHORTS + 1)]
    if longer:
        schedule = [key for key in schedule if key[1] == "churn" and key[3] == 1]
    counts = {"churn": ("churn", 0, warm.COUNT)} if longer else {}
    with patch.object(active, "WAVES", timing.WAVES), patch.dict(requests.CASES, counts):
        for r, key in zip(rows, schedule, strict=True):
            require((r["round"], r["case"], r["server"], r["cohort"]) == key, "timing schedule")
            arm = "split" if r["server"] == "split" else "stock"
            require(identity(r) == ids[arm] and re.fullmatch("[0-9a-f]{64}", r["churn"])
                    and r["churn"] == rows[0]["churn"], "unmatched binary")
            require(r["status"] == "ok" and r["watcher"] is True and r["closed_kib"] > 0, "failed trial")
            require(r.get("warmup") == (warm.WARM if longer else None), "wrong warmup")
            sockets.check(r["sockets"], 0)
            if r["case"] == "waves":
                require(r["clients"] == SIZE, "wrong client count")
                active.check(r)
            else:
                requests.check(r)
            require(type(r["cycle_ns"]) is int and r["cycle_ns"] >= r["cpu_ns"], "cycle CPU")


def count(row):
    return row["checked"] if row["case"] == "waves" else len(row["samples"])


def ratios(rows, key):
    for number in sorted({r["round"] for r in rows}):
        totals = Counter()
        for r in rows:
            if r["round"] == number:
                totals[r["server"]] += r[key]
        yield 2 * totals["split"] / (totals["stock"] + totals["repeat"])


def summarize(rows, *, longer=False):
    for case in (("churn",) if longer else ("waves", "churn")):
        trials = [r for r in rows if r["case"] == case]
        print(case, sum(map(count, trials)), "checked")
        for name in timing.NAMES:
            group = [r for r in trials if r["server"] == name]
            total = sum(map(count, group))
            cpu = sum(r["cpu_ns"] for r in group) / total / 1000
            pss = median(r["end_kib"] for r in group) / 1024
            rate = median(count(r) * 1e9 / r["wall_ns"] for r in group)
            if case == "waves":
                latency = [median(r[key][1] for r in group)
                           for key in ("release_us", "dispatch_us", "exchange_us")]
            else:
                latency = [median(requests.metrics(r)["p99"] for r in group)]
            cycle = sum(r["cycle_ns"] for r in group) / len(group) / 1e6
            print(name, f"{cpu:.3f} us/GET {pss:.2f} MiB {rate:.0f} GET/s {cycle:.2f} ms CPU/cycle",
                  "p99 us", *(f"{v:.2f}" for v in latency))
        groups = [("all", [1])] if longer else [("first", [1]), ("later", [2, 3]), ("all", [1, 2, 3])]
        for label, cohorts in groups:
            part = [r for r in trials if r["cohort"] in cohorts]
            for key in ("cpu_ns", "cycle_ns", "end_kib"):
                print(label, key, *(f"{x:.3f}" for x in ratios(part, key)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    root = parser.parse_args().folder
    graphs = read(root, "heap")
    ids = check_heap(graphs)
    trials = read(root, "timing")
    check_timing(trials, ids)
    longer = read(root, "warm")
    check_timing(longer, ids, longer=True)
    require(longer[0]["churn"] != trials[0]["churn"], "expected two drivers")
    costs = allocated.validate(read(root, "allocated"), {arm: data[0] for arm, data in ids.items()})
    print("Allocated bytes per closing GET", costs)
    for row in graphs:
        live = sum(m["Count"] * m["Size"] for m in row["methods"] if m["Name"] != "ConnectionSlot")
        print(row["batch"], row["arm"], row["phase"], live, "bytes excluding slots,", row["bytes"], "total")
    summarize(trials)
    summarize(longer, longer=True)
