"""Report raw CPU medians and within-round percentage changes separately."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median


def report(path):
    cpu = defaultdict(dict)
    allocated = defaultdict(set)
    orders = defaultdict(set)
    with path.open() as stream:
        for row in csv.DictReader(stream):
            case, variant = row["case"], row["variant"]
            key = int(row["round"]), variant
            count = int(row["count"])
            if key in cpu[case] or count <= 0:
                raise ValueError(row)
            cpu[case][key] = int(row["cpu_ns"]) / count
            allocated[case].add(int(row["allocated_bytes"]) / count)
            orders[case, key[0]].add(int(row["position"]))
    if len(cpu) != 8:
        raise ValueError("missing workload")
    print(path.name, "CPU ns/op, paired changes vs Base, faster rounds")
    for case, samples in cpu.items():
        if len(samples) != 32 or len(allocated[case]) != 1 or any(
                orders[case, i] != set(range(4)) for i in range(8)):
            raise ValueError(case)
        print(f"{case:12} {allocated[case].pop():4.0f} B/op", end="")
        for variant in ("Base", "MethodOnly", "TargetOnly", "Both"):
            times = [samples[i, variant] for i in range(8)]
            print(f"  {variant} {median(times):.2f}", end="")
            if variant != "Base":
                delta = [100 * (t / samples[i, "Base"] - 1) for i, t in enumerate(times)]
                print(f" ({median(delta):+.1f}%, {sum(d < 0 for d in delta)}/8)", end="")
        print()


if __name__ == "__main__":
    for filename in ("results.csv", "repeat.csv"):
        report(Path(__file__).with_name(filename))
