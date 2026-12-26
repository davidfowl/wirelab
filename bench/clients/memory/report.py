"""Replay memory barriers separately from CPU and high-water measurements."""
import argparse
import csv
from itertools import permutations
from math import isfinite
from pathlib import Path
from statistics import median

from . import local, maps, run, shared


def require(condition, why):
    if not condition:
        raise ValueError(why)


def read(path, columns):
    with path.open(newline="") as source:
        reader = csv.DictReader(source)
        require(reader.fieldnames == list(columns), "unexpected CSV columns")
        rows = list(reader)
    require(all(None not in r and None not in r.values() for r in rows), "incomplete row")
    return rows


def checkpoint(rows, name):
    empty = name.startswith("empty")
    server = name != "workstation" and not name.endswith("-ws")
    previous = None
    result = []
    for stage, raw in zip(run.STAGES, rows, strict=True):
        require(raw["stage"] == stage and raw["client"] == name, "wrong barrier or client")
        row = {k: int(v) for k, v in raw.items() if k not in ("stage", "client")}
        require(min(row.values()) >= 0 and row["server_gc"] == int(server), "wrong GC or negative value")
        require(row["warm"] == (0 if empty else run.clients.WARM)
                and row["requests"] == (0 if empty else run.COUNT), "wrong workload")
        require(row["peak_kib"] > 0 and row["rss_kib"] >= row["private_dirty_kib"]
                and row["compacted"] in (0, 1), "invalid process metrics")
        require(row["heap_bytes"] >= row["fragmented_bytes"], "invalid snapshot")
        for metric in ("rss", "pss"):
            require(sum(row[f"{b}_{metric}_kib"] for b in maps.BUCKETS) == row[metric + "_kib"] > 0,
                    "mapping totals differ")
        for bucket in maps.BUCKETS:
            require(row[bucket + "_rss_kib"] >= row[bucket + "_pss_kib"], "invalid mapping")
        if previous:
            # Linux reports approximate VmHWM. It can fall a few pages at
            # the collection barrier. Keep each raw observation as reported.
            for key in ("allocated_bytes", "gen0", "gen1", "gen2"):
                require(row[key] >= previous[key], f"decreasing {key}")
        result.append(row)
        previous = row
    _, warm, done, final = result
    require(final["gen2"] > done["gen2"] and final["compacted"] == 1
            and final["gc_index"] > done["gc_index"], "missing final compacting collection")
    allocated = done["allocated_bytes"] - warm["allocated_bytes"]
    require(allocated > 0, "missing allocation counter")
    summary = {"allocated_B": allocated / (done["requests"] or 1),
               "gen0": done["gen0"] - warm["gen0"], "gen2": done["gen2"] - warm["gen2"],
               "managed_KiB": done["managed_bytes"] / 1024,
               "after_KiB": final["managed_bytes"] / 1024,
               "drop_KiB": (done["managed_bytes"] - final["managed_bytes"]) / 1024,
               "last_commit_KiB": done["committed_bytes"] / 1024,
               "rss_KiB": done["rss_kib"], "pss_KiB": done["pss_kib"], "peak_KiB": done["peak_kib"]}
    for kind in ("jit", "runtime", "file", "anon"):
        summary[kind + "_KiB"] = sum(done[f"{kind}_{mode}_rss_kib"] for mode in ("exec", "other"))
    return summary


def memory(path):
    rows = read(path, run.MEMORY)
    n = len(run.STAGES)
    require(len(rows) == 3 * len(run.PROBES) * n, "missing probe launches")
    results = {name: [] for name in run.PROBES}
    for i in range(3):
        for j, name in enumerate(run.order(run.PROBES, i)):
            start = (i * len(run.PROBES) + j) * n
            group = rows[start:start + n]
            require(all(int(r["round"]) == i and int(r["order"]) == j for r in group), "wrong order")
            results[name].append(checkpoint(group, name))
    print("Allocated B per exchange (empty controls report total observer bytes)")
    for name, group in results.items():
        print(name, *(f"{k} {median(r[k] for r in group):.1f}" for k in group[0]))
    return results


def timing(path, names=run.TIMED):
    rows = read(path, run.COST)
    require(len(rows) == len(names) * 6, "incomplete comparison")
    for row, (i, j, name) in zip(rows, ((i, j, name) for i in range(6)
                                       for j, name in enumerate(run.order(names, i))), strict=True):
        require((int(row["round"]), int(row["order"]), row["client"]) == (i, j, name), "wrong order")
        require(int(row["requests"]) == run.COUNT, "wrong request count")
        for key in run.COST[4:]:
            value = float(row[key])
            require(isfinite(value) and value > 0, f"invalid {key}")
    for key in ("cpu_us", "rss_kib"):
        data = {name: [float(row[key]) for row in rows if row["client"] == name] for name in names}
        pairs = list(zip(data["before"], data["copy"]))
        center = [(a + b) / 2 for a, b in pairs]
        gap = median(100 * abs(a - b) / base for (a, b), base in zip(pairs, center))
        print(key, f"baseline {median(center):.2f} control gap {gap:.1f}%")
        for name in names:
            values = data[name]
            diff = median(100 * (v / base - 1) for v, base in zip(values, center))
            wins = sum(v < min(pair) for v, pair in zip(values, pairs))
            print(name, f"{median(values):.2f} {diff:+.1f}% lower than both {wins}/6")


def interleaved(path):
    rows = read(path, shared.COLUMNS)
    orders = shared.ORDERS * 2
    require(len(rows) == 3 * len(orders) * len(run.REPEAT), "incomplete shared comparison")
    deltas, gaps, wins = [], [], 0
    for process in range(3):
        for i, order in enumerate(orders):
            sample = {}
            for j, name in enumerate(order):
                row = rows[(process * len(orders) + i) * len(order) + j]
                key = (int(row["process"]), int(row["round"]), int(row["order"]), row["client"])
                require(key == (process, i, j, name), "incorrect shared order")
                value = float(row["cpu_ns"])
                require(int(row["n"]) == shared.COUNT and isfinite(value) and value > 0,
                        "invalid shared measurement")
                sample[name] = value
            a, b, trial = sample["before"], sample["copy"], sample["both"]
            center = (a + b) / 2
            deltas.append(100 * (trial / center - 1))
            gaps.append(100 * abs(a - b) / center)
            wins += trial < min(a, b)
        print("shared process", process, f"{median(deltas[-len(orders):]):+.1f}%")
    print("shared CPU", f"{median(deltas):+.1f}% gap {median(gaps):.1f}% lower than both {wins}/{len(deltas)}")


def synchronous(path):
    fields = "round order field framing build n cpu_ns bytes".split()
    rows = read(path, fields)
    order = [(i, j, field, framing, name) for i, names in enumerate(permutations(local.BUILDS))
             for field, framing in local.CASES for j, name in enumerate(names)]
    for row, key in zip(rows, order, strict=True):
        require((int(row["round"]), int(row["order"]), row["field"], row["framing"], row["build"]) == key,
                "wrong synchronous launch order")
        require(int(row["n"]) == local.COUNT, "wrong synchronous count")
        for k in ("cpu_ns", "bytes"):
            require(isfinite(float(row[k])) and float(row[k]) > 0, "invalid synchronous cost")
    savings = {}
    for field, framing in local.CASES:
        group = [r for r in rows if (r["field"], r["framing"]) == (field, framing)]
        for metric in ("cpu_ns", "bytes"):
            before, trial, copy = ([float(row[metric]) for row in group if row["build"] == name]
                                   for name in local.BUILDS)
            center = [(a + b) / 2 for a, b in zip(before, copy)]
            if metric == "bytes":
                require(all(t < min(a, b) for a, t, b in zip(before, trial, copy)),
                        "lost the per-request allocation saving")
                savings[field, framing] = median(c - t for c, t in zip(center, trial))
            change = median(100 * (t / c - 1) for t, c in zip(trial, center))
            gap = median(100 * abs(a - b) / c for a, b, c in zip(before, copy, center))
            print(field, framing, metric, f"{median(center):.1f} to {median(trial):.1f}",
                  f"{change:+.1f}% control gap {gap:.1f}%")

    for framing in ("fixed", "chunked"):
        require(savings["Content-Type", framing] > savings["Content-TypX", "fixed"],
                "lost the extra saving for the known name")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).parent)
    args = parser.parse_args()
    memory(args.root / "memory.csv")
    timing(args.root / "timing.csv")
    print("Repeat with dedicated origin CPU")
    timing(args.root / "repeat.csv", run.REPEAT)
    synchronous(args.root / "local.csv")
    interleaved(args.root / "shared.csv")
