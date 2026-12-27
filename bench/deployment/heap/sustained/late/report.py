"""Reconcile checked socket calls, idle samples, sustained waves and allocation runs."""
import argparse
from pathlib import Path
import re
from statistics import median

from bench.csharp.idle_buffers.capacity.run import MEASURE
from bench.scale.idle.report import require
from ..receive import calls, probe, report as receive
from .. import report as sustained
from .build import HERE
from .run import schedule


def checked(samples, mode, identities):
    # Each original validator uses its own names for the two arms. Check the
    # actual labels before translating. Never merge the two stock launches.
    legacy = {"calls": {"stock": "lazy", "late": "direct"}, "prompt": {"late": "direct"}}
    for sample in samples:
        name = sample["server"]
        require(name in ("stock", "repeat", "late"), "unexpected build")
        key = (mode == "prompt", "stock" if name == "repeat" else name)
        identity = tuple(sample[k] for k in ("library", "client", "app"))
        require(all(re.fullmatch("[0-9a-f]{64}", v) for v in identity), "invalid digest")
        require(identities.setdefault(key, identity) == identity, "build changed across runs")
        yield dict(sample, server=legacy.get(mode, {"late": "lazy"}).get(name, name))


def read(folder):
    identities = {}

    def load(mode):
        samples = receive.records(folder / (mode + ".jsonl"))
        if mode != "trials":
            require([(r["round"], r["server"], r.get("size", 0)) for r in samples] ==
                    list(schedule(mode)), "bad order")
        return list(checked(samples, mode, identities))

    counts = load("calls")
    rows, quiet = receive.reconcile(load("trials"), load("idle"), counts)
    prompt = load("prompt")
    small = receive.small_groups(prompt)
    require(len({r["client"] for r in prompt}) == 1, "different allocation drivers")
    return counts, rows, quiet, small


def report(folder):
    counts, rows, quiet, small = read(folder)
    print("server checked", *calls.COUNTERS, "per GET including unsuccessful calls")
    for sample in counts:
        name = "stock" if sample["server"] == "lazy" else "late"
        n = sample["checked"]
        print(name, n, *(round(sample["calls"][key][0] / n, 4) for key in calls.COUNTERS))
    print("In the sustained driver lazy means LateBuffer")
    sustained.report(rows, quiet)
    print("Four senders")
    for size in probe.SIZES:
        print("body bytes", size)
        print("build CPU-us/GET B/GET PSS-MiB p99-us GET/s")
        for name in ("stock", "direct", "repeat"):
            group = [r for (_, s, n), r in small.items() if s == size and n == name]
            values = [(r["cpu_ns"] / MEASURE / 1000, r["allocated"] / MEASURE,
                       r["pss_kib"] / 1024, float(r["p99_us"]), 1e9 * MEASURE / int(r["wall_ns"]))
                      for r in group]
            print("late" if name == "direct" else name, *(round(median(col), 2) for col in zip(*values)))
        for metric in ("cpu_ns", "allocated"):
            ratios = [2 * small[i, size, "direct"][metric] /
                      (small[i, size, "stock"][metric] + small[i, size, "repeat"][metric]) for i in range(1, 4)]
            print(metric, "vs paired mean", [round(x, 3) for x in ratios])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    report(parser.parse_args().folder)
