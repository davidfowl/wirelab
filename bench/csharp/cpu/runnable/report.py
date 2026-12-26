"""Replay both sides of each launch and retain the gap between identical controls."""
import argparse
import json
from math import isfinite
from pathlib import Path
from statistics import median

from ..threads import GROUPS
from .run import CLIENT, MEASURE, PEERS, SENDERS, SIZE, WARM, WINDOWS, order

COUNTERS = {"groups_ns", "wait_ns", "slices"}
ROLES = set(GROUPS.values()) | {"other"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def natural(n, minimum=0):
    return type(n) is int and n >= minimum


def process(data):
    positive = {"cpu_ns", "pss_kib", "rss_kib", "matched"}
    counts = {"added", "lost", "renamed"}
    require(isinstance(data, dict) and data.keys() == positive | counts | COUNTERS | {"residual_ns"}, "process fields")
    require(all(natural(data[k], 1) for k in positive) and all(natural(data[k]) for k in counts), "process totals")
    require(isinstance(data["groups_ns"], dict), "missing CPU roles")
    for field in COUNTERS:
        groups = data[field]
        require(isinstance(groups, dict) and groups and groups.keys() <= ROLES and
                groups.keys() == data["groups_ns"].keys() and all(natural(n) for n in groups.values()), field)
    require(type(data["residual_ns"]) is int and
            sum(data["groups_ns"].values()) + data["residual_ns"] == data["cpu_ns"], "CPU residual")


def read(lines, plan=SENDERS):
    records = {}
    for (number, position, label), line in zip(order(plan), lines, strict=True):
        launch = json.loads(line)
        rows = launch.pop("rows")
        require(launch == dict(round=number, position=position, label=label, **plan[label],
                               size=SIZE, peers=PEERS, warm=WARM, sweep=PEERS)
                and all(natural(v) for k, v in launch.items() if k != "label"), "launch")
        for i, row in zip(range(1, WINDOWS + 1), rows, strict=True):
            fields = {"window", "requests", "reconnects", "throttles", "gen0", "gen2", "wall_ns", "scan_ns", "allocated"}
            require(row.keys() == fields | {"p50_us", "p99_us", "server", "client"}
                    and all(natural(row[k]) for k in fields), "window counters")
            require(row["window"] == i and row["requests"] == MEASURE and not row["reconnects"], "window identity")
            require(min(row["wall_ns"], row["scan_ns"], row["allocated"]) > 0 and row["gen2"] <= row["gen0"],
                    "wall, scan or allocation")
            require(all(type(row[k]) in (int, float) and isfinite(row[k]) for k in ("p50_us", "p99_us"))
                    and 0 < row["p50_us"] <= row["p99_us"], "latency")
            process(row["server"])
            process(row["client"])
            require({"pool", "sockets", "jit"} <= row["server"]["groups_ns"].keys(), "missing server roles")
            records[number, label, i] = row
    return records


def metrics(row):
    s, c = row["server"], row["client"]
    scale = MEASURE * 1000
    return dict(rps=1e9 * MEASURE / row["wall_ns"], p50=row["p50_us"], p99=row["p99_us"],
                cpu=s["cpu_ns"] / scale, wait=sum(s["wait_ns"].values()) / scale,
                pool_wait=s["wait_ns"]["pool"] / scale, socket_wait=s["wait_ns"]["sockets"] / scale,
                jit_cpu=s["groups_ns"]["jit"] / scale, slices=sum(s["slices"].values()) / MEASURE,
                client_cpu=c["cpu_ns"] / scale, client_wait=sum(c["wait_ns"].values()) / scale,
                alloc=row["allocated"] / MEASURE, pss=s["pss_kib"] / 1024, rss=s["rss_kib"] / 1024)


def report(rows, plan=SENDERS):
    print("Medians of launch windows. Times in µs, slices and allocation bytes per GET, PSS and RSS in MiB.")
    print("mode window", *metrics(next(iter(rows.values()))))
    for mode in plan:
        for i in range(1, WINDOWS + 1):
            group = [metrics(row) for (_, label, window), row in rows.items() if (mode, i) == (label, window)]
            print(mode, i, *(f"{median(d[k] for d in group):.2f}" for k in group[0]))
    # Reduce three successive observations to one median per process.
    # Independent comparisons are by round, not by window or by request.
    first, second, _ = plan
    rounds = sorted({n for n, _, _ in rows})
    for field in ("rps", "p99", "cpu", "wait", "pool_wait", "socket_wait", "client_cpu", "client_wait"):
        changes, larger, smaller, ratios = [], 0, 0, []
        for n in rounds:
            one, a, b = (median(metrics(rows[n, label, i])[field] for i in range(1, WINDOWS + 1))
                         for label in plan)
            changes.append((a + b) / 2 - one)
            larger += min(a, b) > one
            smaller += max(a, b) < one
            if min(a, b) > 0:
                ratios.append(max(a, b) / min(a, b))
        print(f"{field} {second} minus {first} {median(changes):+.2f} [{min(changes):+.2f}..{max(changes):+.2f}] "
              f"both larger {larger}/{len(rounds)}, both smaller {smaller}/{len(rounds)}, max control ratio "
              + (f"{max(ratios):.2f}x" if len(ratios) == len(rounds) else "undefined"))
    print("Windows with shared throttling", sum(bool(r["throttles"]) for r in rows.values()), "of", len(rows))
    print("Max combined scan ms", max(r["scan_ns"] for r in rows.values()) / 1e6)
    for side in ("server", "client"):
        data = [r[side] for r in rows.values()]
        print(side, "sum added/lost/renamed", *(sum(d[k] for d in data) for k in ("added", "lost", "renamed")),
              "max absolute residual µs/GET", max(abs(d["residual_ns"]) for d in data) / MEASURE / 1000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?")
    parser.add_argument("--client", action="store_true")
    args = parser.parse_args()
    plan = CLIENT if args.client else SENDERS
    path = args.path or Path(__file__).with_name("client.jsonl" if args.client else "windows.jsonl")
    with path.open() as stream:
        report(read(stream, plan), plan)
