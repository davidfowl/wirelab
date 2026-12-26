"""Validate the saved #190 experiment and report raw workload medians."""
from fractions import Fraction
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

SIZES = (3, 1024, 65528, 65529, 65530, 65531)
ARMS = ("same1", "same2", "stock", "aligned")
ORDER = ("0123", "0132", "1023", "1032", "2301", "3201", "2310", "3210")


def processes(meta, rows):
    builds = meta["builds"]
    if (set(builds) != {"stock", "aligned"} or type(meta["cpu"]) is not int or
            meta["cpu"] < 0 or not meta["sdk"].startswith("11.")):
        raise ValueError("unexpected build or host")
    drivers = {b["Http11.Benchmarks.dll"] for b in builds.values()}
    libraries = {b["Http11.dll"] for b in builds.values()}
    if (len(drivers) != 1 or len(libraries | drivers) != 3 or
            any(not re.fullmatch("[0-9a-f]{64}", h) for h in libraries | drivers)):
        raise ValueError("expected one driver and two libraries")
    order = ((i, ARMS[int(a)]) for i, seq in enumerate(ORDER, 1) for a in seq)
    data = {}
    for key, row in zip(order, rows, strict=True):
        lib = builds["aligned" if key[1] == "aligned" else "stock"]["Http11.dll"]
        if (type(row["block"]) is not int or (row["block"], row["arm"]) != key
                or row["library"] != lib):
            raise ValueError(f"unexpected launch at {key}")
        peak = 0
        for size, s in zip(SIZES, row["samples"], strict=True):
            if (s["payload"] != size or s["count"] != (32768 if size <= 1024 else 8192)
                    or any(type(s[k]) is not int or s[k] <= 0 for k in
                           ("payload", "count", "cpuTicks", "elapsedTicks", "bytes", "peakBytes"))
                    or s["peakBytes"] < peak):
                raise ValueError(f"invalid sample at {key} for {size}")
            peak = s["peakBytes"]
            data[*key, size] = s
    return data


def benchmark(rows):
    cases = {}
    for row in rows:
        size = int(row["Parameters"].removeprefix("Payload="))
        allocated = row["Memory"]["BytesAllocatedPerOperation"]
        operations = row["Memory"]["TotalOperations"]
        metrics = [m["Value"] for m in row["Metrics"] if m["Descriptor"]["Id"] == "Allocated Memory"]
        if type(operations) is not int or metrics != [allocated]:
            raise ValueError("inconsistent memory measurement")
        if (size in cases or row["Type"] != "ChunkReserveBenchmarks"
                or row["Parameters"] != f"Payload={size}" or row["Method"] != "ServeConnection"
                or type(allocated) is not int or allocated <= 0):
            raise ValueError("unexpected benchmark")
        actual = [m for m in row["Measurements"] if m["IterationMode"] == "Workload"
                  and m["IterationStage"] == "Actual"]
        if sorted(m["IterationIndex"] for m in actual) != [1, 2, 3, 4, 5]:
            raise ValueError("expected five workload measurements")
        times = []
        for m in actual:
            ns, count = m["Nanoseconds"], m["Operations"]
            if (type(ns) not in (float, int) or not math.isfinite(ns) or ns <= 0 or
                    type(count) is not int or count != operations or count <= 0 or count % 16):
                raise ValueError("invalid time or count")
            times.append(ns / count / 1000)
        cases[size] = median(times), allocated
    if set(cases) != set(SIZES):
        raise ValueError("missing or unexpected workload")
    return cases


def compare(pairs):
    cpu, wall = (median(Fraction(b[k] - a[k], a[k]) for a, b in pairs)
                 for k in ("cpuTicks", "elapsedTicks"))
    slower = sum(b["cpuTicks"] > a["cpuTicks"] and b["elapsedTicks"] > a["elapsedTicks"]
                 for a, b in pairs)
    return float(cpu), float(wall), slower, slower >= 7 and min(cpu, wall) > Fraction(5, 100)


def report(folder):
    with (folder / "process.jsonl").open() as log:
        data = processes(json.loads((folder / "builds.json").read_text()), map(json.loads, log))
    for left, right in (ARMS[:2], ARMS[2:]):
        print(right, "vs", left, "CPU us / elapsed us / thread B per request / paired changes / slower both")
        for size in SIZES:
            pairs = [(data[i, left, size], data[i, right, size]) for i in range(1, 9)]
            cpu, wall, slower, flag = compare(pairs)
            stats = ["/".join(f"{median(s[k] / s['count'] / scale for s in arm):.3f}" for arm in zip(*pairs))
                     for k, scale in (("cpuTicks", 10), ("elapsedTicks", 10), ("bytes", 1))]
            print(size, *stats, f"{cpu:+.1%} {wall:+.1%} {slower}/8", "investigate" if flag else "")
    for arm in ARMS:
        print(arm, "median process peak MiB",
              round(median(data[i, arm, SIZES[-1]]["peakBytes"] for i in range(1, 9)) / 2**20, 2))
    print("BenchmarkDotNet workload us and allocated B per request, stock aligned aligned stock")
    runs = [benchmark(json.loads((folder / f"{i}-{arm}.json").read_text())["Benchmarks"])
            for i, arm in enumerate(("stock", "aligned", "aligned", "stock"), 1)]
    for size in SIZES:
        print(size, *(f"{run[size][0]:.3f}/{run[size][1]}" for run in runs))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if sys.argv[1:] else Path(__file__).parent / "results")
