"""Read every untrimmed workload iteration and all independent process samples."""
import json
import math
from pathlib import Path
from statistics import median
import sys

CASES = ("success", "handler", "hints", "staged", "rejection", "get505", "head505")


def builds(folder):
    pair = json.loads((folder / "builds.json").read_text())
    a, b = pair["stock"], pair["utf8"]
    if a["ErrorWrites.dll"] != b["ErrorWrites.dll"] or a["Http11.dll"] == b["Http11.dll"]:
        raise ValueError("unexpected driver or library")


def samples(rows):
    result = {}
    for name, row in zip(CASES, rows, strict=True):
        n = row["count"]
        if (row["name"] != name or n != 16384 or
                any(type(row[k]) is not int or row[k] <= 0 for k in ("cpuTicks", "elapsedTicks", "bytes", "peakBytes"))):
            raise ValueError(f"invalid process sample for {name}")
        result[name] = (row["cpuTicks"] / (10 * n), row["elapsedTicks"] / (10 * n),
                        row["bytes"] / n, row["peakBytes"] / 2**20)
    return result


def short(root):
    builds(root)
    launches = []
    processes = []
    for index, key in enumerate(("stock", "utf8", "utf8", "stock"), 1):
        stem = f"{index}-{key}"
        data = json.loads((root / f"{stem}.json").read_text())
        direct = samples(map(json.loads, (root / f"{stem}.jsonl").read_text().splitlines()))
        processes.append(direct)
        rows = {}
        for case in data["Benchmarks"]:
            name = case["Parameters"].removeprefix("Scenario=")
            times = [m["Nanoseconds"] / m["Operations"] / 1000 for m in case["Measurements"]
                     if m["IterationStage"] == "Actual" and m["IterationMode"] == "Workload"]
            if (name in rows or case["Method"] != "Serve" or len(times) != 5
                    or not all(math.isfinite(t) and t > 0 for t in times)):
                raise ValueError(f"invalid {stem} {name}")
            rows[name] = case["Memory"]["BytesAllocatedPerOperation"], median(times)
        if rows.keys() != direct.keys():
            raise ValueError(f"missing benchmark in {stem}")
        launches.append(rows)
    print("BDN bytes and raw elapsed median (us), stock/utf8 then utf8/stock")
    for name in CASES:
        print(name, *[f"{r[name][0]} / {r[name][1]:.3f}" for r in launches])
    print("Separate process samples, CPU us / elapsed us / thread B per connection")
    for name in CASES:
        print(name, *[f"{p[name][0]:.3f} / {p[name][1]:.3f} / {p[name][2]:.2f}" for p in processes])
    print("Process peaks in MiB", *(round(max(r[3] for r in p.values()), 2) for p in processes))
    return [[row[name][0] for name in CASES] for row in launches]


def repeat(root):
    builds(root)
    data = {}
    for line in (root / "repeat.jsonl").read_text().splitlines():
        row = json.loads(line)
        key = row["pair"], row["tiered"], row["build"]
        if key in data:
            raise ValueError("duplicate process launch")
        data[key] = samples(row["samples"])
    expected = [(i, tier, k) for i in range(1, 9) for tier in ((1, 0) if i % 2 else (0, 1))
                for k in (("stock", "utf8") if i % 4 in (1, 0) else ("utf8", "stock"))]
    if list(data) != expected:
        raise ValueError("expected eight balanced pairs per tiering mode")
    for tier in (1, 0):
        print("Tiering", tier, "| CPU us stock/utf8, paired CPU %, elapsed %, slower on both, bytes stock/utf8")
        for name in CASES:
            pairs = [(data[i, tier, "stock"][name], data[i, tier, "utf8"][name]) for i in range(1, 9)]
            slower = sum(a[0] < b[0] and a[1] < b[1] for a, b in pairs)
            changes = [median((b[j] / a[j] - 1) * 100 for a, b in pairs) for j in (0, 1)]
            flag = slower >= 7 and min(changes) > 5
            print(name, *(round(median(x[0] for x in arm), 3) for arm in zip(*pairs)),
                  *(round(d, 1) for d in changes), slower,
                  *(round(median(x[2] for x in arm), 2) for arm in zip(*pairs)), "investigate" if flag else "")
        for key in ("stock", "utf8"):
            print(key, "median process peak MiB", round(median(
                max(r[3] for r in data[i, tier, key].values()) for i in range(1, 9)), 2))


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / "results"
    original = short(folder)
    if len(sys.argv) == 1 or (folder / "cpu").is_dir():
        repeat(folder / "cpu")
    if len(sys.argv) == 1 or (folder / "release").is_dir():
        print("Shipping writer against restored string calls")
        if short(folder / "release") != original:
            raise ValueError("recorded allocation counts differ from the private comparison")
        if len(sys.argv) == 1 or (folder / "release/cpu").is_dir():
            repeat(folder / "release/cpu")
