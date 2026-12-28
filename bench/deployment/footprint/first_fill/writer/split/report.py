"""Replay each decision against both controls in the six balanced blocks."""
import argparse
from fractions import Fraction
from itertools import chain
from pathlib import Path
from statistics import median
from unittest.mock import patch

from ... import report as base
from ...paced import report as paced
from ..growth.report import check_size
from .run import ARMS, BUILDS, LANES, artifacts, schedule

HERE = Path(__file__).parent
ROUNDS = range(1, 7)


def paired(pins, old):
    expected = {"client", "nginx"} | {
        f"{arm}/{name}" for arm in ("stock", "inline") for name in ("Store", "Probe", "jit/Http11.dll")}
    if set(old) != expected or any(pins.get(k.replace("inline/", "both/")) != v for k, v in old.items()):
        raise ValueError("growth artifacts changed")


def validate(pins, rows, probe, seen=None):
    for row in rows:
        if "failed" in row:
            raise ValueError("failed launch")
        check_size(row)
    # Reuse the original checks for the larger set of named executables.
    with patch.object(base, "BUILDS", BUILDS), patch.object(base, "schedule", lambda p, nginx: schedule(p)):
        return base.check(pins, rows, probe, seen, nginx=True)


def capture(folder, prior, live=False):
    pins, trials = base.read(folder / "trials.jsonl")
    extra, probes = base.read(folder / "probe.jsonl")
    if pins != extra or (live and pins != artifacts(folder)):
        raise ValueError("different binaries")
    for name in ("probe.jsonl", "trials.jsonl"):
        old, _ = base.read(prior / name)
        paired(pins, old)
    seen = set()
    ordinary = validate(pins, trials, False, seen)
    counts = validate(pins, probes, True, seen)
    paced.verify(chain(trials, probes))
    return ordinary, counts


def print_values(label, values):
    print(label, *(round(float(x), 2) for x in values))


def allocations(row):
    return Fraction(row["last"]["allocated"] - row["first"]["allocated"], base.REQUESTS)


def compare(rows, counts):
    groups = []
    for lanes in LANES:
        batch = {a: [rows[n, lanes, a] for n in ROUNDS] for a in ARMS}
        print(lanes, "senders. Idle/warm/end/anon MiB, CPU us/GET server/client, GET/s,",
              "p99 ms dispatch/exchange/release/scheduled, late waves, throttled periods")
        for arm, records in batch.items():
            data = [base.metrics(r) + [r["scheduled_us"][1]/1000] for r in records]
            print_values(arm, [*map(median, zip(*data)), paced.delays(records)[0],
                               sum(r["cgroup"]["nr_throttled"] for r in records)])
            if arm in BUILDS:
                print_values("  allocated B/GET", [allocations(counts[n, lanes, arm]) for n in (1, 2)])

        for arm in BUILDS[1:]:
            triples = list(zip(batch["stock"], batch[arm], batch["repeat"], strict=True))
            group = [[r["cpu_ns"] for r in t] + [r["end"]["Pss"] for r in t] for t in triples]
            groups.append(group)
            print(arm, "CPU and memory gates", *base.decision(group))
            for label, get in (("CPU", lambda r: r["cpu_ns"]), ("PSS", lambda r: r["end"]["Pss"]),
                               ("scheduled p99", lambda r: r["scheduled_us"][1])):
                values = [[get(r) for r in t] for t in triples]
                changes = [100 * (base.ratio(t) - 1) for t in values]
                gap = max(200*abs(a-b)/(a+b) for a, _, b in values)
                print(label, "paired %", [round(float(x), 2) for x in changes],
                      "median", round(float(median(changes)), 2),
                      "below both", sum(c < min(a, b) for a, c, b in values),
                      "max stock gap %", round(gap, 2))
                if label == "PSS":
                    for n, (a, c, b) in enumerate(values, 1):
                        if c >= min(a, b):
                            print("  miss round", n, "stock / candidate / repeat KiB", a, c, b)

        for arm in ("read", "writer"):
            pairs = list(zip(batch[arm], batch["both"], strict=True))
            print_values(f"both vs {arm}, paired CPU / end PSS / scheduled p99 %",
                         [median(100*(get(b)/get(a)-1) for a, b in pairs) for get in (
                             lambda r: r["cpu_ns"], lambda r: r["end"]["Pss"], lambda r: r["scheduled_us"][1])])
    base.verify(groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    parser.add_argument("prior", nargs="?", type=Path, default=HERE.parent / "growth")
    parser.add_argument("--live", action="store_true", help="also require matching files on disk")
    args = parser.parse_args()
    compare(*capture(args.folder, args.prior, args.live))
