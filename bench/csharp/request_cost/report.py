"""Validate the raw matrix and summarize processes rather than individual trials."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

from run import order


def read(path, groups=8):
    trials = defaultdict(dict)
    with path.open() as data:
        for row in csv.DictReader(data):
            batch, group, position, trial, requests = (int(row[k]) for k in
                ("batch", "group", "position", "trial", "requests"))
            tier, mode, build = row["tier"], row["mode"], row["build"]
            if (group < 1 or not 1 <= position <= 4 or order(group - 1)[position - 1] != build or
                    requests != 4096 or row["bytes"] != "65536" or row["framing"] != "fixed"):
                raise ValueError(row)
            key = batch, tier, mode, group, build
            if trial in trials[key] or not 1 <= trial <= 5:
                raise ValueError(row)
            cpu = int(row["cpu_ticks"]) / (10 * requests)
            alloc = int(row["managed_bytes"]) / requests
            if min(cpu, alloc, int(row["wall_ticks"])) <= 0:
                raise ValueError(row)
            trials[key][trial] = (cpu, alloc)
    if groups < 4 or groups % 4:
        raise ValueError("Incomplete run order")
    expected = {(batch, tier, mode, group, name)
                for batch, count in ((1, groups), (16, 4))
                for tier in ("default", "off") for mode in ("buffered", "reader")
                for group in range(1, count+1) for name in order(group-1)}
    if trials.keys() != expected or any(len(t) != 5 for t in trials.values()):
        raise ValueError("Missing or unexpected trials")
    return {key: tuple(map(median, zip(*values.values()))) for key, values in trials.items()}


def comparisons(values):
    for batch, tier, mode in sorted({k[:3] for k in values}):
        series = {name: [values[k] for k in sorted(values)
                         if k[:3] == (batch, tier, mode) and k[4] == name] for name in order(0)}
        base, signal, repeat, clock = ([v[0] for v in series[n]]
                                      for n in ("base", "signal", "repeat", "clock"))
        signal_mean = [(a+b)/2 for a,b in zip(signal, repeat)]
        noise = [abs(b-a) for a,b in zip(signal, repeat)]
        print(f"\n{batch} request(s) per connection, tiering {tier}, {mode}")
        for name, samples in series.items():
            cpu, alloc = zip(*samples)
            print(f"  {name:7} CPU {median(cpu):.3f} [{min(cpu):.3f}, {max(cpu):.3f}] us/req, "
                  f"managed {median(alloc):.1f} B/req")
        print(f"  identical |delta| median {median(noise):.3f}, max {max(noise):.3f} us/req")
        # Check whether averaging two launches hides a consistent change.
        for name, samples in (("signal", signal), ("repeat", repeat)):
            change = [s-b for s,b in zip(samples, base)]
            print(f"  {name} alone vs base {median(change):+.3f} us/req, "
                  f"higher {sum(d > 0 for d in change)}/{len(change)}")
        for label, before, after in (("#19", base, signal_mean), ("#22", signal_mean, clock)):
            delta = [b-a for a,b in zip(before, after)]
            print(f"  {label}: paired CPU delta {median(delta):+.3f} "
                  f"[{min(delta):+.3f}, {max(delta):+.3f}] us/req, "
                  f"higher {sum(d > 0 for d in delta)}/{len(delta)}, "
                  f"above same-group |delta| {sum(d > n for d,n in zip(delta, noise))}/{len(delta)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path)
    parser.add_argument("--groups", type=int, default=8)
    args = parser.parse_args()
    comparisons(read(args.samples, args.groups))
