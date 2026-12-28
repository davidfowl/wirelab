"""Check the budget ledger and report process costs separately."""
import argparse
import json
from pathlib import Path
from statistics import median
import subprocess

from . import orders
from .capture import BIN, HERE, MIB, PEERS, QUIET_NS, WAVES, builds, require, schedule

ARCHIVE = {
    "Credit.dll": "57039aec67b2a44a1aa5f1b822bd55b7e26d1264f75aed89ff1109e5d9142527",
    "Http11.dll": "d1f042e7ee5ccbac748e08e4e2e8634dadf552f35fca55f7173951458a078ac6",
    "Credit.runtimeconfig.json": "61967546b0e36f19315f729893499d38533ccbdacf275af75252ba63c8a7d4e9",
}
DIAGNOSTIC = ARCHIVE | {
    "Credit.dll": "2de96275e3ee6960ca25a82d4a9de2c430e3ba4b0b56d4b6555aa37935542a6a"
}
PHASES = ("initial", "heads", "held", "returned", "quiet")


def read(path, folder=None):
    with path.open() as data:
        expected = (DIAGNOSTIC if path.name == "lifetime.jsonl" else ARCHIVE) if folder is None else builds(folder)
        require(json.loads(next(data)) == expected, "builds")
        return list(map(json.loads, data))


def lifetime(row):
    sample = row["lifetime"]
    last = row["waves"][-1]["quiet"]
    require(all(type(sample[k]) is int and sample[k] >= 0 for k in
                ("tracked", "before", "after", "heap_before", "heap_after", "gen2_before", "gen2_after", "free")),
            "lifetime counters")
    require(sample["free"] == row["size"] * PEERS and
            sample["tracked"] == PEERS * WAVES >= sample["before"] >= sample["after"], "weak targets")
    require(sample["gen2_after"] > sample["gen2_before"] >= last["gc"][2], "missing collection")
    require(min(sample["heap_before"], sample["heap_after"], sample["pss"]["Pss"]) > 0, "lifetime memory")
    return (sample["before"], sample["after"], sample["heap_before"] / MIB, sample["heap_after"] / MIB,
            last["pss"]["Pss"] / 1024, sample["pss"]["Pss"] / 1024)


def check(rows, diagnostic=False, *, plan_for=schedule, is_streaming=None):
    groups, seen = [], set()
    for row, plan in zip(rows, plan_for(), strict=True):
        require((row["batch"], row["size"], row["encoding"]) == plan and "failed" not in row, "order")
        require(len(row["waves"]) == WAVES, "wave count")
        require(("lifetime" in row) == diagnostic, "wrong measurement mode")
        if diagnostic:
            lifetime(row)
        size = row["size"]
        capacity = PEERS * size
        debit = 0 if is_streaming and is_streaming(row) else size
        held = capacity - PEERS * debit
        previous = [0] * 5
        for index, g in enumerate(row["waves"]):
            require(g["size"] == size, "body size")
            require(g["marks"] == [["initial", capacity],
                                   *[["admitted", i, capacity - i * debit] for i in range(1, PEERS + 1)],
                                   ["held", held], ["refused", 503, held], ["health", 200, held],
                                   ["completed", PEERS], ["returned", capacity]], "observations")
            require(type(g["refusal_ns"]) is int and 0 < g["refusal_ns"] <
                    g["returned"]["wall_ns"] - g["held"]["wall_ns"], "refusal interval")
            require(set(g["cgroup"]) == {"nr_throttled", "nr_periods", "throttled_usec"}
                    and all(type(t) is int and t >= 0 for t in g["cgroup"].values()), "quota counters")
            wall = 0
            for phase in PHASES:
                point = g[phase]
                require(all(type(x) is int and x >= 0 for x in
                        (*point["pss"].values(), *point["gc"], point["heap"], point["allocated"],
                         point["cpu_ns"], point["wall_ns"], point["handlers"], point["free"])), "counter")
                require(0 < point["pss"]["Pss_Anon"] <= point["pss"]["Pss"] and point["heap"] > 0,
                        "memory")
                counters = [point["cpu_ns"], point["allocated"], *point["gc"]]
                require(len(counters) == 5 and all(a <= b for a, b in zip(previous, counters))
                        and point["wall_ns"] > wall, "counter order")
                previous, wall = counters, point["wall_ns"]
                require(point["free"] == (held if phase in ("heads", "held") else capacity), "free credit")
                reached = index + (phase in ("held", "returned", "quiet"))
                require(point["handlers"] == PEERS * reached, "handler count")
            require(g["quiet"]["wall_ns"] - g["returned"]["wall_ns"] >= QUIET_NS, "quiet interval")
            key = tuple(g[p]["cpu_ns"] for p in PHASES)
            require(key not in seen and g["returned"]["cpu_ns"] > g["initial"]["cpu_ns"], "duplicate or empty")
            seen.add(key)
            groups.append(g)
    return groups


def verify(groups):
    orders.judge(orders.render(groups))
    lines = []
    for g in groups:
        balances = [m[-1] for m in g["marks"] if m[0] != "completed"]
        lines.append(" ".join(map(str, [g["size"], *balances])))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Credit.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=60)
    expected = [f"{g['size'] * PEERS} {g['size'] * PEERS}" for g in groups]
    require(result.splitlines() == expected, "Lean ledger")
    print(len(groups), "wave balances matched Lean")


def metrics(g):
    start, end = g["initial"], g["returned"]
    return [*(g[p]["pss"]["Pss"] / 1024 for p in PHASES),
            g["quiet"]["heap"] / MIB, (end["allocated"] - start["allocated"]) / MIB,
            (end["cpu_ns"] - start["cpu_ns"]) / 1e6, g["refusal_ns"] / 1e6,
            g["quiet"]["gc"][2] - start["gc"][2]]


def summarize(rows, groups):
    print("wave, PSS MiB (initial, heads, held, returned, quiet), quiet heap MiB, allocated MiB,"
          " CPU ms, refusal ms, gen2 collections")
    for size in (MIB, 16 * MIB):
        for encoding in ("fixed", "chunked"):
            matched = [r for r in rows if r["size"] == size and r["encoding"] == encoding]
            runs = [r["waves"] for r in matched]
            print(size // MIB, "MiB", encoding, "medians across", len(runs), "processes")
            for index, waves in enumerate(zip(*runs, strict=True), 1):
                print(index, *(round(median(col), 3) for col in zip(*map(metrics, waves), strict=True)))
            change = [(w[-1]["quiet"]["pss"]["Pss"] - w[0]["initial"]["pss"]["Pss"]) / 1024 for w in runs]
            print("  final minus baseline PSS MiB", *(round(t, 2) for t in change),
                  "median", round(median(change), 2))
            if "lifetime" in matched[0]:
                print("  weak targets, heap MiB, PSS MiB (each before / after collection)",
                      *(round(median(col), 3) for col in zip(*map(lifetime, matched), strict=True)))
    if "lifetime" in rows[0]:
        print("  totals tracked / before / after",
              *(sum(row["lifetime"][k] for row in rows) for k in ("tracked", "before", "after")))
    print("uploads", PEERS * len(groups), "decoded MiB", sum(g["size"] * PEERS for g in groups) // MIB,
          "503s and health checks", len(groups), "each")
    print("max refusal ms", round(max(g["refusal_ns"] for g in groups) / 1e6, 3),
          "quota throttles", sum(g["cgroup"]["nr_throttled"] for g in groups))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, help="fresh capture, omit for archive")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--build", type=Path, help="diagnostic binary folder for a fresh capture")
    args = parser.parse_args()
    if bool(args.build) != bool(args.path and args.diagnostic):
        parser.error("only a fresh diagnostic needs --build")
    if args.path:
        rows = read(args.path, args.build or BIN)
    else:
        rows = read(HERE / ("lifetime.jsonl" if args.diagnostic else "trials.jsonl"))
    groups = check(rows, args.diagnostic)
    verify(groups)
    summarize(rows, groups)
