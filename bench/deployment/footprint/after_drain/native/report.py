"""Compare ordinary Native AOT launches separately from weak-handle observations."""
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from ...accepts import report as costs
from ...report import read, require
from ...run import check as sockets
from .. import report as heap
from . import probe

HERE = Path(__file__).parent
ARMS = {"base": "stock", "four": "clear", "repeat": "stock"}


def sample(point, previous, total, peers=0, listening=1):
    for key in ("before", "after"):
        counts = point[key]
        require(counts == dict(listening=listening, established=peers, other=0, duplicates=0)
                and all(type(v) is int for v in counts.values()), "socket state")
    require(type(point["total"]) is type(point["alive"]) is int and
            peers <= point["alive"] <= point["total"] == total, "weak targets")
    gc = point["gc"]
    collections = gc["collections"]
    require(all(type(x) is int and x > 0 for x in (gc["allocated"], gc["used"], gc["lastCommitted"]))
            and len(collections) == 3 and all(type(x) is int for x in collections)
            and collections[0] >= collections[1] >= collections[2] >= 2, "GC counters")
    if previous is not None:
        require(gc["allocated"] >= previous["allocated"] and
                all(a >= b + 2 for a, b in zip(collections, previous["collections"], strict=True)),
                "two full collections")
    return gc


def check(pins, weak, timed, live=None):
    inputs, _ = heap.read(heap.HERE)
    require(set(pins) == {f"{a}/{f}" for a in probe.ARMS for f in probe.FILES}
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())
            and len(set(pins.values())) == len(pins) - 2, "artifact manifest")
    for arm in probe.ARMS:
        require(pins[f"{arm}/jit/Http11.dll"] == inputs[f"{arm}/host/Http11.dll"]
                and pins[f"{arm}/weak/Store.dll"] == pins["stock/weak/Store.dll"]
                and pins[f"{arm}/weak/Store.runtimeconfig.json"] == inputs[f"{arm}/host/Store.runtimeconfig.json"],
                "library or weak host mismatch")
    if live is not None:
        require(probe.pins(live) == pins, "files differ from capture")
    costs.trials(timed)
    for row in timed:
        require(row["build"] == pins[ARMS[row["policy"]] + "/Store"], "different executable")
        require(type(row["quiet_ns"]) is int and row["quiet_ns"] >= 250_000_000
                and type(row["drained_pss"]) is int and row["drained_pss"] > 0, "drain")
        sockets(row["drained"], 0)
        # A readiness dial or final redial can still be retiring. Only the
        # later, settled samples promise the precise live count.
        for state in (row["first"], row["initial"]):
            require(set(state) == set(row["drained"]) and state["listening"] == 1
                    and all(type(v) is int and v >= 0 for v in state.values()), "socket sample")
        load = row["load"]
        require(all(type(x) is int for x in (load["checked"], load["warmup"], load["cpuNs"], load["wallNs"], row["pss"]))
                and 0 < load["p99us"] < math.inf, "timing")
    for row, case in zip(weak, probe.schedule(), strict=True):
        require(all(type(row[k]) is int for k in ("batch", "slots", "peers", "groups")) and
                tuple(row[k] for k in ("batch", "slots", "peers", "groups", "engine", "arm")) == case,
                "weak schedule")
        _, _, peers, groups, _, _ = case
        gc = sample(row["ready"], None, 0)
        load = row["load"]
        if peers:
            require(load is not None and type(load["checked"]) is int and load["checked"] == 2000, "weak traffic")
            gc = sample(load["active"], gc, peers + 1, peers)
        else:
            require(load is None, "zero-client launch")
        total = 1 + peers * groups if peers else 0
        gc = sample(row["empty"], gc, total)
        sample(row["stopped"], gc, total, listening=0)
        require(row["stopped"]["alive"] <= row["empty"]["alive"], "weak target reappeared")


def timing(rows):
    print("ordinary GETs timed / warmup", *(sum(r["load"][k] for r in rows) for k in ("checked", "warmup")))
    print("case arm medians: CPU us/GET, active PSS MiB, p99 us, GET/s, drained PSS MiB")
    for case in costs.timing.CASES:
        samples = [[(*costs.measures(r), r["drained_pss"]/1024) for r in rows
                    if r["case"] == case and r["policy"] == arm] for arm in ARMS]
        for arm, values in zip(("stock", "clear", "repeat"), samples, strict=True):
            print(case, arm, *(round(median(col), 2) for col in zip(*values)))
        for i, name in ((0, "CPU"), (1, "PSS"), (2, "p99"), (4, "drained PSS")):
            pairs = [(a[i], b[i], c[i]) for a, b, c in zip(*samples, strict=True)]
            changes = [200 * b / (a + c) - 100 for a, b, c in pairs]
            print(name, "paired %", [round(x, 2) for x in changes], "median", round(median(changes), 2),
                  "below both", sum(b < min(a, c) for a, b, c in pairs),
                  "max stock spread %", round(max(200*abs(a-c)/(a+c) for a, _, c in pairs), 2))


def report(live=None):
    root = live or HERE
    with (root / "weak.jsonl").open() as stream:
        pins, weak = json.loads(next(stream)), list(map(json.loads, stream))
    timed = read(root / "timing.jsonl")
    check(pins, weak, timed, live)
    timing(timed)
    print("diagnostic GETs", sum(r["load"]["checked"] for r in weak if r["load"]))
    print("batch slots peers groups engine arm total alive at first GET / empty / stopped")
    for r in weak:
        print(*(r[k] for k in ("batch", "slots", "peers", "groups", "engine", "arm")),
              r["empty"]["total"], r["load"]["active"]["alive"] if r["load"] else "-",
              r["empty"]["alive"], r["stopped"]["alive"])


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None)
