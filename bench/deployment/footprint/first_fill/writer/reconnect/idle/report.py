"""Recount idle EOF trials and replay the CPU and memory decisions in Lean."""
from pathlib import Path
import re
from statistics import median
import sys

from bench.deployment.footprint.conserve import report as gates
from .. import report as turnover
from ..run import GETS, PEERS
from .run import ARMS, COUNTS, artifacts, schedule

HERE = Path(__file__).parent
require = turnover.require


def check(pins, rows, live=None):
    expected = {"client"} | {name + "/" + f for name in ARMS[:2]
                             for f in ("Store", "Probe", "jit/Http11.dll")}
    require(set(pins) == expected and len(set(pins.values())) == len(expected)
            and all(re.fullmatch("[0-9a-f]{64}", x) for x in pins.values()), "artifacts")
    if live:
        require(artifacts(live) == pins, "files differ from capture")
    turnover.validate(rows, schedule(), pins)


def metrics(row):
    groups = row["cycles"]
    last = groups[-1]
    timed = sum(c["checked"] for c in groups)
    return dict(all_cpu=sum(c["group_cpu_ns"] for c in groups),
                paced_cpu=sum(c["cpu_ns"] for c in groups),
                client=sum(c["client_cpu_ns"] for c in groups),
                end=last["end"]["pss"]["Pss"], empty=last["empty"]["pss"]["Pss"],
                rate=round(1e9 * timed / sum(c["wall_ns"] for c in groups)),
                exchange=last["exchange_us"][1], scheduled=last["scheduled_us"][1],
                dispatch=last["dispatch_us"][1])


def compare(rows, count):
    data = {(r["batch"], r["server"]): metrics(r) for r in rows
            if r["groups"] == count and r["server"] in ARMS}
    triples = [[data[n, arm] for arm in ARMS] for n in range(1, 7)]
    timed = (GETS - 2 * count) * PEERS
    print(count, "groups, medians of six launches")
    print("server, us/GET all / paced / client, MiB end / empty, paced GET/s,",
          "last-group p99 ms dispatch / exchange / scheduled")
    for arm in ARMS:
        def mid(name):
            return median(data[n, arm][name] for n in range(1, 7))
        values = [mid("all_cpu")/PEERS/GETS/1000, mid("paced_cpu")/timed/1000,
                  mid("client")/timed/1000, mid("end")/1024, mid("empty")/1024,
                  mid("rate"), mid("dispatch")/1000, mid("exchange")/1000, mid("scheduled")/1000]
        print(arm, *(round(v, 2) for v in values))
    for name in ("paced_cpu", "end", "all_cpu", "empty"):
        values = [[r[name] for r in group] for group in triples]
        changes = [float(gates.ratio(t) - 1) * 100 for t in values]
        print(name, "paired %", [round(v, 2) for v in changes], "median", round(median(changes), 2),
              "below both", sum(c < min(a, b) for a, c, b in values),
              "above both", sum(c > max(a, b) for a, c, b in values),
              "max stock spread %", round(max(200 * abs(a-b)/(a+b) for a, _, b in values), 2))
    for cpu, memory in (("paced_cpu", "end"), ("all_cpu", "empty")):
        records = [[r[k] for k in (cpu, memory) for r in group] for group in triples]
        print(cpu, memory, *gates.decision(records))
        yield records


def report(folder):
    pins, rows = turnover.base.read(folder / "trials.jsonl")
    check(pins, rows, folder if folder != HERE else None)
    turnover.verify(rows)
    gates.verify([records for count in COUNTS for records in compare(rows, count)])
    print("groups, batch, probe, allocated MiB before first forced GC, post-GC MiB open / empty,",
          "allocated bytes per paced GET / per peer replaced")
    for row in rows:
        if row["server"] in ARMS:
            continue
        last = row["cycles"][-1]
        allocated = last["quiet"]["gc"]["allocated"] - row["idle"]["gc"]["allocated"]
        cycles = row["cycles"]
        paced = sum(c["end"]["gc"]["allocated"] - c["warm"]["gc"]["allocated"] for c in cycles)
        between = sum(b["warm"]["gc"]["allocated"] - a["end"]["gc"]["allocated"]
                      for a, b in zip(cycles, cycles[1:]))
        print(row["groups"], row["batch"], row["server"], round(allocated / 2**20, 3),
              *(round(last[k]["gc"]["used"]/2**20, 3) for k in ("collected", "empty_collected")),
              round(paced / sum(c["checked"] for c in cycles), 2),
              round(between / (len(cycles)-1) / PEERS, 2) if len(cycles) > 1 else "-")


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
