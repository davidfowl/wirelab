"""Verify archived inputs, replay paired decisions and summarize in physical units."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median

from ...report import read as deployment
from .run import CASES, MIB, SETTINGS, STAGES, schedule, variant

HERE = Path(__file__).parent
MEASURES = ("MiB", "CPU-us", "GET/s", "p50-us", "p99-us", "exchange-p99-us")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_probe(row):
    arm, cfg = row["arm"], row["config"]
    budget = SETTINGS[arm]
    require(cfg["GCHeapHardLimit"] == cfg["TotalAvailableMemoryBytes"], "available bytes")
    if arm == "hard":
        require(cfg["GCHeapHardLimit"] == 16 * MIB, "heap limit")
    else:
        require(cfg["GCHeapHardLimit"] > 16 * MIB, "unexpected heap limit")
        require(cfg["GCGen0MaxBudget"] == budget.get("GCGen0MaxBudget", 200 * MIB),
                "Gen0 budget")
    require(cfg["GCRegionSize"] == budget.get("GCRegionSize", 0), "region size")
    require(cfg["GCConserveMem"] == 0, "conserve")
    a, b = row["before"], row["after"]
    require(0 < a["allocated"] < b["allocated"], "allocation counter")
    require(len(a["collections"]) == len(b["collections"]) == 3 and
            all(0 <= x <= y for x, y in zip(a["collections"], b["collections"])), "GC counts")


def validate(row, job, hashes):
    batch, case, arm, probe = job
    require((row["batch"], row["case"], row["arm"], row["probe"]) == job, "schedule")
    require((row["warmup"], row["checked"]) == CASES[case], "GET counts")
    for key in ("idle", "warm", "end", "cpuNs", "wallNs"):
        require(type(row[key]) is int and row[key] > 0, key)
    for key in ("latency", "exchange"):
        p50, p99 = row[key]
        require(0 < p50 <= p99 and math.isfinite(p99), key)
    if case == "four":
        require(row["exchange"] == row["latency"], "four senders")
    if probe:
        validate_probe(row)
    else:
        require(all(row[k] is None for k in ("before", "after", "config")), "instrumented timing")

    client = "load" if case == "four" else "active"
    files = {"Store", client, "Http11.dll"}
    if arm == "jit":
        files.update(("Store.dll", "Store.runtimeconfig.json"))
    require(set(row["hashes"]) == files, "files")
    for name, digest in row["hashes"].items():
        if name == client:
            key = name
        elif arm == "jit":
            key = f"jit/{name}"
        elif name == "Http11.dll":
            key = "combined-library" if variant(arm) == "combined" else "original-library"
        else:
            key = (variant(arm), probe)
        require(re.fullmatch("[0-9a-f]{64}", digest) and hashes.setdefault(key, digest) == digest,
                "binary changed")


def read(folder):
    stages, hashes = {}, {}
    for stage in STAGES:
        with (folder / f"{stage}.jsonl").open() as stream:
            rows = list(map(json.loads, stream))
        for row, job in zip(rows, schedule(stage), strict=True):
            validate(row, job, hashes)
            require(("samples" in row) == (stage == "sampled"), "sampling schedule")
            if stage == "sampled":
                require(row["samples"] and all(type(v) is int and v > 0 for v in row["samples"]),
                        "missing or invalid samples")
        stages[stage] = rows
    # JIT and AOT may consume the same managed library. Executables
    # must distinguish controls, variants and diagnostic builds.
    binaries = [v for k, v in hashes.items() if isinstance(k, tuple)]
    require(len(set(binaries)) == 6, "identical artifacts")
    require(hashes["original-library"] != hashes["combined-library"], "missing read/write edit")
    with (folder / "compare.jsonl").open() as stream:
        builds, trials = deployment(stream)
    require(set(trials) == {"aot", "shared"} and all(
        r["status"] == "ok" for group in trials.values() for r in group), "deployment pair")
    require(builds["native/Store"] == hashes["stock", False]
            and builds["active"] == hashes["active"]
            and all(builds[k] == v for k, v in hashes.items()
                    if isinstance(k, str) and k.startswith("jit/")), "deployment inputs")
    return stages


def metrics(r):
    count = r["checked"]
    return (r["end"] / 1024, r["cpuNs"] / count / 1000, count * 1e9 / r["wallNs"],
            *r["latency"], r["exchange"][1])


def allocated(r):
    return (r["after"]["allocated"] - r["before"]["allocated"]) / r["checked"]


def high(row):
    return max(row["warm"], *row["samples"], row["end"])


def high_wins(rows, case, arm):
    peaks = {(r["batch"], r["arm"]): high(r) for r in rows if r["case"] == case}
    return sum(peaks[i, arm] < min(peaks[i, "stock"], peaks[i, "repeat"]) for i in range(1, 5))


def paired(rows, case, arm):
    groups = {(r["batch"], r["arm"]): metrics(r) for r in rows if r["case"] == case}
    beats, ratios = 0, []
    for batch in range(1, 5):
        a, b, trial = (groups[batch, name] for name in ("stock", "repeat", arm))
        beats += trial[0] < min(a[0], b[0])
        ratios.append([v / ((x + y) / 2) for x, y, v in zip(a, b, trial)])
    relative = list(map(median, zip(*ratios)))
    passed = beats == 4 and relative[2] >= 1 and max(relative[1], *relative[3:]) <= 1
    if "samples" in rows[0]:
        passed = passed and high_wins(rows, case, arm) == 4
    return beats, relative, passed


def show(stages):
    print("Medians", *MEASURES, "and within-round % changes from the two-control mean")
    for stage, rows in stages.items():
        print(stage, sum(r["checked"] for r in rows), "timed-interval GETs")
        for case, arm in dict.fromkeys((r["case"], r["arm"]) for r in rows):
            group = [r for r in rows if (r["case"], r["arm"]) == (case, arm)]
            if group[0]["probe"]:
                print(case, arm, "B/GET", *(f"{allocated(r):.2f}" for r in group))
                continue
            values = map(median, zip(*(metrics(r) for r in group)))
            print(case, arm, *(f"{v:.2f}" for v in values))
            if stage == "sampled":
                print("  sampled high MiB", *(f"{high(r)/1024:.2f}" for r in group))
            if case != "screen" and arm not in ("stock", "repeat"):
                beats, ratios, passed = paired(rows, case, arm)
                print("  ", f"{beats}/4", *(f"{100*(v-1):+.2f}%" for v in ratios),
                      "pass" if passed else "miss")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    show(read(parser.parse_args().folder))
