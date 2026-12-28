"""Compare ordinary memory across groups and diagnostic heaps after drain."""
import argparse
from pathlib import Path

from ...paced.retained import report as base
from ...paced.retained.run import artifacts
from ..growth.report import check_size

HERE = Path(__file__).parent
MIB = 1 << 20


def checkpoints(row):
    probe = row["server"].endswith("-probe")
    expected = {"empty", "empty_ns"} | ({"empty_collected"} if probe else set())
    for i, group in enumerate(row["cycles"], 1):
        check_size(group)
        counters = group["cgroup"]
        if (set(counters) != {"nr_periods", "nr_throttled", "throttled_usec"}
                or any(type(v) is not int or v < 0 for v in counters.values())):
            raise ValueError("bad cgroup counters")
        keys = {"empty", "empty_ns", "empty_collected"} & group.keys()
        if keys != (expected if i == base.CYCLES else set()):
            raise ValueError("empty checkpoint order")
    last = row["cycles"][-1]
    if type(last["empty_ns"]) is not int or last["empty_ns"] < base.QUIET * 10**9:
        raise ValueError("short wait after drain")
    gc = base.snapshot(last["empty"], 0, row["processes"], probe, last["drained"].get("gc"))
    if probe:
        base.snapshot(last["empty_collected"], 0, row["processes"], True, gc, collect=True)


def check(pins, rows, prior, live=False):
    for name in ("probe.jsonl", "trials.jsonl"):
        if base.read(prior / name)[0] != pins:
            raise ValueError("different artifacts from the 1 KiB run")
    if live and pins != artifacts(prior, nginx=True):
        raise ValueError("different executable on disk")
    base.check(pins, rows)
    for row in rows:
        checkpoints(row)


def numbers(values):
    return " ".join(f"{v:.2f}" for v in values)


def ordinary(row):
    groups = row["cycles"]
    last = groups[-1]
    points = [row["idle"], *(c["end"] for c in groups), last["quiet"], last["drained"], last["empty"]]
    print(row["senders"], row["server"], row["batch"], *(base.mib(p) for p in points))
    for name in ("cpu_ns", "client_cpu_ns"):
        print(" ", name, "us/GET", numbers(c[name]/c["checked"]/1000 for c in groups))
    for name in ("exchange_us", "scheduled_us"):
        print(" ", name, "p99 ms", numbers(c[name][1]/1000 for c in groups))
    print("  GET/s", numbers(c["checked"]*1e9/c["wall_ns"] for c in groups),
          "late", base.paced.delays(groups)[0])


def diagnostic(row):
    groups = row["cycles"]
    last = groups[-1]
    points = [last[k] for k in ("quiet", "collected", "empty", "empty_collected")]
    print(row["senders"], row["server"], row["batch"], *(base.mib(p) for p in points))
    print("  gen2", *(p["gc"]["collections"][2] for p in points))
    print("  managed MiB", numbers(p["gc"]["used"]/MIB for p in points))
    print("  committed at last GC MiB", numbers(p["gc"]["lastCommitted"]/MIB for p in points))
    print("  collected open minus empty KiB", (points[1]["gc"]["used"]-points[3]["gc"]["used"])/1024)
    print("  allocated B/GET", numbers((c["end"]["gc"]["allocated"]-c["warm"]["gc"]["allocated"])
                                      /c["checked"] for c in groups))


def report(folder, prior, live):
    pins, rows = base.read(folder / "trials.jsonl")
    check(pins, rows, prior, live)
    cycles = [c for row in rows for c in row["cycles"]]
    base.paced.verify(cycles, validate=base.paced.clocks.check)
    print(sum(c["checked"] for c in cycles), "measured GETs,",
          sum(c["final_checked"] for c in cycles), "final GETs,",
          sum(c["cgroup"]["nr_throttled"] for c in cycles), "throttled periods across groups")
    print("senders, host, batch, PSS MiB idle / groups 1–3 / quiet / drained / empty")
    for row in rows:
        if not row["server"].endswith("-probe"):
            ordinary(row)
    print("senders, probe, batch, PSS MiB quiet / collected / empty / empty collected")
    for row in rows:
        if row["server"].endswith("-probe"):
            diagnostic(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    parser.add_argument("prior", nargs="?", type=Path, default=HERE.parent / "growth")
    parser.add_argument("--live", action="store_true", help="also compare the files on disk")
    args = parser.parse_args()
    report(args.folder, args.prior, args.live)
