"""Check the matched trials and report paired differences in server CPU."""
import csv
from pathlib import Path
from statistics import median
import sys

from bench.report import summarize
from .run import BUILDS, order


def report(name, rows):
    probe = name == "probe"
    paired = name == "current"
    labels = ("default", "inline") if paired else BUILDS
    sizes = (3,) if probe else (3, 65536)
    if not rows or len(rows) % (4 * len(labels) * len(sizes)):
        raise ValueError("expected complete four-trial blocks")
    workload = set()
    cpu = {}
    for index, row in enumerate(rows):
        group, pos = divmod(index, len(labels))
        trial, size = divmod(group, len(sizes))
        expected = (labels[::-1] if trial % 2 else labels) if paired else order(trial)
        label = row["mode" if paired else "build"]
        if (int(row["trial"]) != trial+1 or int(row["position"]) != pos+1 or label != expected[pos]
                or int(row.get("body_bytes", "3")) != sizes[size]
                or (paired and row["build"] != name)
                or (not paired and not probe and row["mode"] != name)):
            raise ValueError("unmatched trial or incorrect order")
        n = int(row["requests"])
        if n <= 0 or n % 64:
            raise ValueError("incomplete connections")
        if probe:
            parts = [int(row[k + "_alloc"]) for k in ("receive", "handler", "send", "other")]
            if (row["workload"] != "links" or int(row["writes"]) != n or min(parts) < 0
                    or sum(parts) != int(row["total_alloc"]) or int(row["cpu_ticks"]) <= 0):
                raise ValueError("inconsistent stream counters")
            workload.add((n, row["read_bytes"], row["write_bytes"]))
            cost = int(row["cpu_ticks"]) / (10*n)
        else:
            workload.add((n, row["warmup"]))
            cost = float(row["cpu_us_per_request"])
        cpu.setdefault((sizes[size], label), []).append(cost)
    if len(workload) != 1:
        raise ValueError("unequal workloads")

    print(name)
    for size in sizes:
        if not probe:
            summarize([dict({k: v for k, v in r.items() if k not in ("mode", "build")},
                            server=r["mode" if paired else "build"])
                       for r in rows if int(r["body_bytes"]) == size])
        for label in labels:
            selected = [r for r in rows if int(r.get("body_bytes", 3)) == size
                        and r["mode" if paired else "build"] == label]
            field = "total_alloc" if probe else "voluntary"
            count = median(int(r[field])/int(r["requests"]) for r in selected)
            print(f"{size} B {label} CPU {median(cpu[size,label]):.3f} µs/req, {field} {count:.3f}/req")
        pairs = [labels] if paired else [("before","bridge"), ("bridge","after"), ("before","after"), ("after","repeat")]
        for a, b in pairs:
            delta = [y-x for x,y in zip(cpu[size,a], cpu[size,b], strict=True)]
            print(f"{size} B {b} minus {a} paired median {median(delta):+.3f} µs/req, "
                  f"median absolute difference {median(map(abs,delta)):.3f}, higher in {sum(d>0 for d in delta)}/{len(delta)}")


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
    for name in ("default", "inline", "probe", "current"):
        with (directory / (name + ".csv")).open() as file:
            report(name, list(csv.DictReader(file)))
