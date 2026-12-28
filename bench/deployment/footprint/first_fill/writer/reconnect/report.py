"""Compare fixed totals and preserve the different denominators for timed replies."""
from pathlib import Path
import sys
from unittest.mock import patch

from ..repeated import report as prior
from .run import GETS, PEERS, schedule, sizing, waves

base = prior.base
require = base.require
HERE = Path(__file__).parent


def check(pins, rows, root):
    for name in ("trials.jsonl", "probe.jsonl"):
        require(pins == base.read(root / name)[0], "different artifacts")
    validate(rows, schedule(), pins)


def validate(rows, plan, pins):
    seen = set()
    for row, (batch, count, arm) in zip(rows, plan, strict=True):
        n = waves(count)
        require("failed" not in row and (row["batch"], row["groups"], row["server"]) ==
                (batch, count, arm), "launch order")
        require(row["binary"] == pins[base.key("stock" if arm == "repeat" else arm)] and row["processes"] == 1, "host")
        require(row["senders"] == PEERS and row["waves_per_group"] == n, "workload")
        with (sizing(count), patch.object(base, "CYCLES", count),
              patch.object(base.active, "WAVES", n)):
            base.launch(row, seen)
            prior.checkpoints(row)
        total = 0
        for c in row["cycles"]:
            require(type(c["group_cpu_ns"]) is int and c["group_cpu_ns"] >= c["cpu_ns"],
                    "group CPU excludes work")
            total += c["warm"]["peers"] + c["checked"] + c["final_checked"]
        require(total == GETS * PEERS, "request total")


def show(row):
    groups = row["cycles"]
    last = groups[-1]
    count = sum(c["checked"] for c in groups)
    print("batch", row["batch"], "groups", len(groups), row["server"], "paced", count)
    print("  PSS MiB idle / ends / quiet / empty", base.mib(row["idle"]),
          *(base.mib(c["end"]) for c in groups), base.mib(last["quiet"]), base.mib(last["empty"]))
    if "gc" in row["idle"]:
        # Before the final diagnostic collection. Includes the seed but
        # excludes the final sweep, exactly one GET per original peer.
        a, b = row["idle"]["gc"], last["quiet"]["gc"]
        print("  allocated MiB", round((b["allocated"] - a["allocated"]) / 2**20, 3),
              "collections", [y-x for x, y in zip(a["collections"], b["collections"])],
              "managed MiB after GC (open / empty)",
              *(round(last[k]["gc"]["used"] / 2**20, 3) for k in ("collected", "empty_collected")))
    else:
        print("  server us/GET incl setup", round(sum(c["group_cpu_ns"] for c in groups)/PEERS/GETS/1000, 2),
              "paced server / client", *(round(sum(c[k] for c in groups)/count/1000, 2)
                                         for k in ("cpu_ns", "client_cpu_ns")),
              "paced GET/s", round(1e9*count/sum(c["wall_ns"] for c in groups)))
        print("  final group p99 ms dispatch / exchange / scheduled",
              *(round(last[k][1]/1000, 2) for k in ("dispatch_us", "exchange_us", "scheduled_us")),
              "late", base.paced.delays(groups)[0])


def report(folder, root):
    pins, rows = base.read(folder / "trials.jsonl")
    check(pins, rows, root)
    verify(rows)
    for row in rows:
        show(row)


def verify(rows):
    cycles = [c for row in rows for c in row["cycles"]]

    def validate(group):
        with patch.object(base.paced.clocks, "WAVES", len(group["wave_ns"])):
            return base.paced.clocks.check(group)

    base.paced.verify(cycles, validate=validate)
    print(len(rows)*GETS*PEERS, "GETs,", sum(c["checked"] for c in cycles), "paced,",
          sum(c["cgroup"]["nr_throttled"] for c in cycles), "throttled periods")


if __name__ == "__main__":
    report(*[Path(p) for p in sys.argv[1:]] if len(sys.argv) > 1 else (HERE, HERE.parent / "growth"))
