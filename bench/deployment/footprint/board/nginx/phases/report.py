"""Check the phases on every process clock, then compare complete launches."""
from pathlib import Path
from statistics import median
import subprocess
import sys

from .. import report as prior
from ..capture import PEERS, artifacts, difference, placement, require, run
from .capture import HERE, PHASES

CLIENT = "b08d579d90c3165a984fade44ef39d9502082712c3803d541e1b3647e00f669e"


def ledger(row):
    prior.accounting(row)
    n = row["processes"]
    costs = [[total] + [0] * len(PHASES) for total in row["process_cpu_ns"]]
    last = [0] * n
    start = None
    for g in row["cycles"]:
        for mark in ("connected", "reused"):
            prior.factors.snapshot(g.get(mark, {}), PEERS, n, False)
        spans = g.get("spans", {})
        require(set(spans) == set(PHASES), "missing or extra phase")
        for i, phase in enumerate(PHASES, 1):
            pair = spans[phase]
            require(len(pair) == 2 and all(len(v) == n and all(type(x) is int and x >= 0
                    for x in v) for v in pair), "clock shape")
            before, after = pair
            if start is None:
                start = before
            require(all(a <= b <= c for a, b, c in zip(last, before, after, strict=True)),
                    "reversed or overlapping phases")
            delta = difference(after, before)
            require(all(count == 0 or dt > 0 for count, dt in zip(g["sockets"], delta, strict=True)),
                    "missing CPU on active process")
            if phase in ("timed", "close"):
                field = "process_cpu_ns" if phase == "timed" else "process_close_ns"
                require(delta == g[field], "inconsistent phase CPU")
            for process, ns in zip(costs, delta, strict=True):
                process[i] += ns
            last = after
    require(start is not None and all(dt <= p[0] for dt, p in
            zip(difference(last, start), costs, strict=True)), "phases outside whole clock")
    return costs


def verify(rows):
    lines, expected = [], []
    for row in rows:
        processes = ledger(row)
        lines.append(" ".join(str(ns) for p in processes for ns in p))
        totals = tuple(map(sum, zip(*processes, strict=True)))
        expected.append((*totals, totals[0] - sum(totals[1:])))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Ledger.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=90)
    actual = [tuple(map(int, line.split())) for line in result.splitlines()]
    require(actual == expected, "process accounting disagrees with Lean")
    return actual


def summarize(rows, totals):
    print("mean server CPU us per socket:", *PHASES, "rest whole")
    for arm in prior.BUILDS:
        group = [t for row, t in zip(rows, totals, strict=True) if row["arm"] == arm]
        columns = [sum(col) / (1000 * len(group) * run.GROUPS * PEERS)
                   for col in zip(*group, strict=True)]
        print(arm, *(round(v, 3) for v in (*columns[1:], columns[0])))
    indexed = {(r["batch"], r["arm"]): t for r, t in zip(rows, totals, strict=True)}
    for arm in prior.ARMS:
        pairs = [(indexed[b, arm], indexed[b, "nginx"]) for b in prior.capacity.BATCHES]
        setup = [a[1] / (1000 * run.GROUPS * PEERS) for a, _ in pairs]
        print(arm, "setup us/socket range", round(min(setup), 2), round(max(setup), 2),
              "rounds above nginx in both setup and close",
              sum(a[1] > b[1] and a[5] > b[5] for a, b in pairs))
    print("median PSS MiB per group: connected warm end reused drained")
    for arm in prior.BUILDS:
        for i in range(run.GROUPS):
            groups = [row["cycles"][i] for row in rows if row["arm"] == arm]
            print(arm, i + 1, *(round(median(g[mark]["pss"]["Pss"] for g in groups)/1024, 3)
                               for mark in ("connected", "warm", "end", "reused", "drained")))


def report(root):
    pins, rows = prior.factors.read(root / "trials.jsonl")
    previous, _ = prior.factors.read(HERE.parent / "trials.jsonl")
    require(pins == (dict(previous, client=CLIENT) if root == HERE else artifacts(root))
            and pins["client"] != previous["client"], "builds")
    windows = prior.validate(pins, rows)
    totals = verify(rows)
    with placement("one"):
        prior.factors.replay(windows)
    prior.capacity.streaks(windows)
    print(sum(PEERS + g["checked"] + g["final_checked"] for g in windows), "GETs checked")
    summarize(rows, totals)
    print("Earlier breakdown below groups setup + first + reuse + rest as remainder per GET")
    prior.summarize(rows)


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
