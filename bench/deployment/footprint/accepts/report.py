"""Replay queue accounting and paired trials without opening any dump."""
from pathlib import Path
from statistics import median
import sys

from . import heap, timing
from ..report import read, require, validate
from ..run import check

HERE = Path(__file__).parent


def counts(rows):
    require(len(rows) == 12, "incomplete heap capture")
    for r, expected in zip(rows, heap.order(), strict=True):
        validate(r)
        batch, arm, peers = expected
        require((r["batch"], r["policy"], r["peers"]) == expected and
                r["slots"] == 1024 and r["arm"] == "jit-probe", "heap order")
        waiting = r["slots"] - peers
        accepting = min(4, waiting) if arm == "four" else waiting
        for key, size, number in (("operations", 96, accepting), ("eventArgs", 296, accepting),
                                  ("waiters", 88, waiting - accepting)):
            group = r["accepts"][key]
            require(group["count"] >= group["pending"] == number and group["pendingBytes"] == number * size
                    and group["bytes"] == group["count"] * size, key)
    identities(rows)


def identities(rows):
    builds = {}
    for r in rows:
        key = "base" if r["policy"] == "repeat" else r["policy"]
        require(builds.setdefault(key, r["build"]) == r["build"], "changed binary")
    require(builds["base"] != builds["four"], "missing candidate")


def trials(rows, interrupted=False):
    order = list(timing.order())
    if interrupted:
        order = order[:29]
    require(len(rows) == len(order), "incomplete timing")
    for r, expected in zip(rows, order, strict=True):
        require((r["batch"], r["case"], r["policy"]) == expected, "timing order")
        _, peers, warm, n = timing.CASES[r["case"]]
        check(r["sockets"], peers)
        if not interrupted:
            require(r["observationNs"] > 0, "missing socket observation")
            if r["case"] != "close":
                check(r["initial"], peers)
        load = r["load"]
        require(r["slots"] == 1024 and load["checked"] == n and load["warmup"] == warm, "workload")
        require(min(r["pss"], load["cpuNs"], load["wallNs"]) > 0 and
                0 <= load["p50us"] <= load["p99us"], "costs")
        if r["case"] == "close":
            require(load["redials"] == n, "expected fresh connections")
        elif r["case"] == "many":
            require(load["redials"] == 0, "unexpected timed reconnect")
        else:
            require(0 < load["redials"] < n, "missing mixed reuse")
    identities(rows)


def measures(r):
    load = r["load"]
    n = load["checked"]
    return (load["cpuNs"] / n / 1000, r["pss"] / 1024, load["p99us"], n * 1e9 / load["wallNs"])


def report(folder):
    memory, timed = (read(folder / name) for name in ("heap.jsonl", "timing.jsonl"))
    counts(memory)
    trials(read(HERE / "interrupted.jsonl"), interrupted=True)
    trials(timed)
    print("first socket snapshots differing from final",
          sum(r["initial"] != r["sockets"] for r in timed))
    for peers in (0, 4, 1000):
        print("peers", peers, "managed bytes saved after collection", end=" ")
        for batch in (1, 2):
            values = {r["policy"]: r["collected"]["used"] for r in memory
                      if (r["peers"], r["batch"]) == (peers, batch)}
            print(values["base"] - values["four"], end=" ")
        print()
    print("medians per arm: CPU us/GET, PSS MiB, p99 us, GET/s")
    for case in timing.CASES:
        data = {arm: [measures(r) for r in timed if r["case"] == case and r["policy"] == arm]
                for arm in ("base", "four", "repeat")}
        for arm, entries in data.items():
            print(case, arm, *(round(median(col), 2) for col in zip(*entries)))
        for i, name in enumerate(("CPU", "PSS", "p99")):
            pairs = [(a[i], b[i], c[i]) for a, b, c in zip(*data.values(), strict=True)]
            print(name, "below both", sum(y < min(x, z) for x, y, z in pairs),
                  "above both", sum(y > max(x, z) for x, y, z in pairs),
                  "paired %", [round(200 * y / (x + z) - 100, 1) for x, y, z in pairs])


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
