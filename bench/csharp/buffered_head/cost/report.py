"""Replay the four-copy gates. Never drop a noisy or compiling sample."""
import csv
from pathlib import Path
import sys

from bench.csharp.buffered_head.check import check
from bench.csharp.early_tier.report import RULE
from bench.csharp.jit_quiet.report import verify
from bench.scale.kestrel.dated.report import gates, require

HERE = Path(__file__).resolve().parent
MODES = ("control", "forward", "reverse")
SHAPES = ("links", "wide", "many")
METRICS = ("process_ns", "thread_ns", "wall_ns", "allocated")


def schedule(mode):
    reverse = mode == "reverse"
    order = (2, 3, 0, 1) if reverse else (0, 1, 2, 3)
    for shape in (SHAPES[::-1] if reverse else SHAPES):
        for exchange in (reverse, not reverse):
            n = 2048 if exchange else 32768 if shape == "links" else 8192
            for turn in range(4):
                for position in range(4):
                    yield shape, exchange, n, turn, position, order[(turn + position) % 4]


def load(folder, mode):
    with (folder / f"{mode}.csv").open() as stream:
        return list(csv.DictReader(stream))


def replay(rows, mode, stock, direct):
    require(mode in MODES and stock != direct, "builds")
    groups = {}
    for row, (shape, exchange, n, turn, position, slot) in zip(rows, schedule(mode), strict=True):
        require((row["mode"], row["shape"], row["exchange"], int(row["round"]), int(row["position"]),
                 int(row["slot"]), int(row["requests"])) ==
                (mode, shape, str(exchange), turn, position, slot, n), "schedule")
        expected = stock if mode == "control" or slot in (0, 3) else direct
        require(row["library"] == expected, "assembly")
        record = {key: int(row[key]) for key in (*METRICS, "jit")}
        require(all(v >= 0 for v in record.values()) and
                0 < record["thread_ns"] <= record["process_ns"] and record["wall_ns"] > 0, "clock")
        groups.setdefault((shape, exchange, n), [[] for _ in range(4)])[slot].append(record)
    return groups


def middle(slots, metric):
    return [sum(sorted(r[metric] for r in copy)[1:3]) for copy in slots]


def score(slots):
    ns = middle(slots, "process_ns")
    compiled = sum(r["jit"] for copy in slots for r in copy)
    locked = max(r["allocated"] for copy in slots[1:3] for r in copy) <= min(
        r["allocated"] for copy in (slots[0], slots[3]) for r in copy)
    return ns, gates(ns[1:3], [ns[0], ns[3]]), locked, compiled


def budget(lines, hosted):
    # Equal line and exchange work counts within each measurement, but
    # different counts between them. Cross multiply before any rounding.
    line_ns, n = lines
    hosted_ns, m = hosted
    a = max(line_ns[0], line_ns[3]) * m
    b = min(line_ns[1:3]) * m
    total = min(hosted_ns[0], hosted_ns[3]) * n
    return [a, b, total], 10 * a < 10 * b + total


def report(folder, controls):
    stock, direct = (r["library"] for r in check(controls))
    cpu_cases, budgets = [], []
    print("mode shape path, process CPU ns/head x4, caller CPU ns/head x4, allocation B/head x4,"
          " CPU gate, allocation gate, JIT delta")
    for mode in MODES:
        groups = replay(load(folder, mode), mode, stock, direct)
        costs = {}
        for (shape, whole, n), slots in groups.items():
            cpu, passed, locked, jit = score(slots)
            costs[shape, whole] = cpu, n
            cpu_cases.append(([cpu[1], cpu[2], cpu[0], cpu[3]], passed))
            values = [[round(v / (2 * n), 2) for v in middle(slots, key)]
                      for key in ("process_ns", "thread_ns", "allocated")]
            print(mode, shape, "host" if whole else "lines", *values, passed, locked, jit)
        if mode != "control":
            for shape in SHAPES:
                fields, blocked = budget(costs[shape, False], costs[shape, True])
                a, b, total = fields
                print(mode, shape, "optimistic saving %", round(100 * (a - b) / total, 2),
                      "below 10%", blocked)
                budgets.append((fields, blocked))
    verify(RULE, cpu_cases)
    verify(HERE / "Budget.lean", budgets)


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE,
           Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent)
