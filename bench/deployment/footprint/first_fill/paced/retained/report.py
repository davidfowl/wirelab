"""Check three cohorts in each process, then separate ordinary and GC observations."""
from pathlib import Path
import re
import sys
from unittest.mock import patch

from .. import report as paced
from ...report import active, read, require
from .run import CYCLES, PEERS, QUIET, WAVES, key, schedule

HERE = Path(__file__).parent


def snapshot(point, peers, processes, probe, before=None, collect=False):
    require(set(point) == ({"peers", "pss", "gc"} if probe else {"peers", "pss"})
            and point["peers"] == peers, "snapshot or socket count")
    p = point["pss"]
    require(set(p) == {"Pss", "Pss_File", "Pss_Anon", "Pss_Shmem"}
            and all(type(v) is int and v >= 0 for v in p.values()) and p["Pss"] > 0
            and 0 <= 2 * p["Pss"] - sum(p.values()) < 3 * processes, "PSS counters")
    if not probe:
        return
    gc = point["gc"]
    require(set(gc) == {"allocated", "used", "lastCommitted", "collections"}
            and len(gc["collections"]) == 3
            and all(type(v) is int and v >= 0 for v in
                    (gc["allocated"], gc["used"], gc["lastCommitted"], *gc["collections"]))
            and gc["allocated"] > 0 and gc["used"] > 0, "GC sample")
    if before:
        require(gc["allocated"] >= before["allocated"] and
                all(a <= b for a, b in zip(before["collections"], gc["collections"])), "GC counters fell")
        if collect:
            require(gc["collections"][2] >= before["collections"][2] + 2, "missing full collections")
    return gc


def launch(row, seen):
    arm, cycles, processes = row["server"], row["cycles"], row["processes"]
    probe = arm.endswith("-probe")
    require(len(cycles) == CYCLES, "cycle count")
    require(row.get("config") == {"GCConserveMem": "0"} if probe else "config" not in row, "GC config")
    gc = snapshot(row["idle"], 0, processes, probe)
    for i, cycle in enumerate(cycles, 1):
        last = i == CYCLES
        require(("quiet" in cycle) == ("quiet_ns" in cycle) == last
                and ("collected" in cycle) == (last and probe), "checkpoint order")
        warm = snapshot(cycle["warm"], PEERS, processes, probe, gc)
        gc = snapshot(cycle["end"], PEERS, processes, probe, warm)
        if probe:
            require(gc["allocated"] > warm["allocated"], "no allocation during measured GETs")
        if last:
            require(type(cycle["quiet_ns"]) is int and cycle["quiet_ns"] >= QUIET * 10**9, "short wait")
            gc = snapshot(cycle["quiet"], PEERS, processes, probe, gc)
            if probe:
                gc = snapshot(cycle["collected"], PEERS, processes, probe, gc, collect=True)
        gc = snapshot(cycle["drained"], 0, processes, probe, gc)
        require(cycle["final_checked"] == PEERS and type(cycle["client_cpu_ns"]) is int
                and cycle["client_cpu_ns"] > 0, "incomplete driver")
        active.check(dict(cycle, clients=PEERS, server=arm, status="ok", samples_kib=[],
                          idle_kib=row["idle"]["pss"]["Pss"], warm_kib=cycle["warm"]["pss"]["Pss"],
                          end_kib=cycle["end"]["pss"]["Pss"]))
        paced.clocks.check(cycle)
        waves = tuple(cycle["wave_ns"])
        require(max(cycle["peak_waiters"]) <= row["senders"] and waves not in seen, "sender count or replay")
        seen.add(waves)


def check(pins, rows):
    expected = {key(arm) for _, _, arm in schedule()} | {"client", "stock/jit/Http11.dll", "inline/jit/Http11.dll"}
    require(set(pins) == expected and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()), "artifact list")
    seen = set()
    with patch.object(active, "WAVES", WAVES):
        for row, plan in zip(rows, schedule(), strict=True):
            arm = row["server"]
            require("failed" not in row and (row["batch"], row["senders"], arm) == plan, "launch order")
            require(row["binary"] == pins[key(arm)] and row["processes"] == (5 if arm == "nginx" else 1), "host")
            launch(row, seen)


def mib(point):
    return f'{point["pss"]["Pss"]/1024:.2f}'


def report(folder):
    pins, rows = read(folder / "trials.jsonl")
    check(pins, rows)
    if folder.resolve() == HERE.resolve():
        require(pins == read(paced.HERE / "trials.jsonl")[0], "changed binaries since paced run")
    cycles = [c for r in rows for c in r["cycles"]]
    paced.verify(cycles, validate=paced.clocks.check)
    print(sum(c["checked"] for c in cycles), "measured GETs and",
          sum(c["final_checked"] for c in cycles), "final GETs")
    print("batch, senders, server, MiB idle/end1/end2/end3/quiet/drained,",
          "µs/GET server/client, late waves, late despite short span")
    for r in rows:
        if r["server"].endswith("-probe"):
            continue
        group = r["cycles"]
        last = group[-1]
        count = sum(c["checked"] for c in group)
        print(r["batch"], r["senders"], r["server"], mib(r["idle"]), *(mib(c["end"]) for c in group),
              mib(last["quiet"]), mib(last["drained"]),
              *(round(sum(c[k] for c in group) / count / 1000, 2) for k in ("cpu_ns", "client_cpu_ns")),
              *paced.delays(group)[:2])
    print("batch, senders, probe, MiB quiet/collected pairs for PSS, managed estimate,",
          "last committed, collection counts at quiet/collected")
    for r in rows:
        if not r["server"].endswith("-probe"):
            continue
        last = r["cycles"][-1]
        points = last["quiet"], last["collected"]
        print(r["batch"], r["senders"], r["server"], *map(mib, points),
              *(round(p["gc"][k] / 2**20, 2) for k in ("used", "lastCommitted") for p in points),
              *(p["gc"]["collections"] for p in points))


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
