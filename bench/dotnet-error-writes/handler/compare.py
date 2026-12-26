"""Check measured identities and compare fixed blocks without trimming."""
import json
from pathlib import Path
from statistics import median
import sys

import bdn
from capture import HERE, schedule

ARMS = ("stock", "utf8", "repeat")
PAIRS = (("stock", "utf8"), ("stock", "repeat"), ("repeat", "utf8"))


def validate(rows, builds):
    stock, utf8 = builds["stock"], builds["utf8"]
    if stock["Http11.dll"] == utf8["Http11.dll"] or stock["ErrorWrites.dll"] != utf8["ErrorWrites.dll"]:
        raise ValueError("invalid build comparison")
    data = {}
    for row, key in zip(rows, schedule(), strict=True):
        if (row["block"], row["tier"], row["arm"]) != key:
            raise ValueError("wrong launch order")
        files = utf8 if row["arm"] == "utf8" else stock
        if row["library"] != files["Http11.dll"] or row["driver"] != files["ErrorWrites.dll"]:
            raise ValueError("unexpected assembly")
        handler = row["handler"]
        if len(handler) != 4:
            raise ValueError("missing handler window")
        for w in [row["success"], *handler]:
            if (w["count"] != 16384 or
                    any(type(w[k]) is not int or w[k] <= 0 for k in ("cpuTicks", "elapsedTicks", "bytes", "peakBytes")) or
                    any(type(w[k]) is not int or w[k] < 0 for k in ("methods", "local", "jitTicks", "gen0")) or
                    w["local"] > w["methods"]):
                raise ValueError("invalid window counters")
        data[key] = {"success": [row["success"]], "early": handler[:1], "later": handler[1:]}
    return data


def total(windows, field):
    return sum(w[field] for w in windows)


def compare(a, b):
    # One pair per block, even for the three later windows.
    ratios = [(total(right, "cpuTicks") / total(left, "cpuTicks"),
               total(right, "elapsedTicks") / total(left, "elapsedTicks"))
              for left, right in zip(a, b, strict=True)]
    if len(ratios) != 8:
        raise ValueError("expected eight pairs")
    cpu, elapsed = (median(column) for column in zip(*ratios))
    slower = sum(x > 1 and y > 1 for x, y in ratios)
    return (cpu - 1) * 100, (elapsed - 1) * 100, slower, slower >= 7 and min(cpu, elapsed) > 1.05


def report(folder):
    builds = json.loads((folder / "builds.json").read_text())
    with (folder / "windows.jsonl").open() as f:
        data = validate(map(json.loads, f), builds)
    for tier in (1, 0):
        print("Tiering", tier)
        for phase in ("success", "early", "later"):
            arms = {k: [data[i, tier, k][phase] for i in range(1, 9)] for k in ARMS}
            print(phase, "median CPU us, elapsed us, bytes per operation | methods, local, JIT ms, Gen0 per phase | launches with JIT")
            for arm, samples in arms.items():
                print(arm, *(round(median(total(w, k) / total(w, "count") / scale for w in samples), 3)
                             for k, scale in (("cpuTicks", 10), ("elapsedTicks", 10), ("bytes", 1))),
                      *(round(median(total(w, k) for w in samples) / scale, 3)
                        for k, scale in (("methods", 1), ("local", 1), ("jitTicks", 10000), ("gen0", 1))),
                      sum(total(w, "methods") > 0 for w in samples))
            for left, right in PAIRS:
                cpu, elapsed, both, flag = compare(arms[left], arms[right])
                print(f"{right}/{left}: CPU {cpu:+.1f}% elapsed {elapsed:+.1f}% both slower {both}/8",
                      "investigate" if flag else "")
        for arm in ARMS:
            peaks = [max(w["peakBytes"] for phase in data[i, tier, arm].values() for w in phase)
                     for i in range(1, 9)]
            print(arm, "median peak MiB", round(median(peaks) / 2**20, 2))
    for launch in json.loads((folder / "bdn.json").read_text()):
        if launch["hashes"] != builds[launch["build"]]:
            raise ValueError("BenchmarkDotNet assembly mismatch")
    bdn.report(folder)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results")
