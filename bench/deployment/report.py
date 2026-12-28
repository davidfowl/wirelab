"""Verify the full deployment schedule and compare builds within each round."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from bench.scale.active.report import check, metrics
from .run import PROFILES, SIZE, files, plan

HERE = Path(__file__).parent


def read(lines):
    before, *rows, after = map(json.loads, lines)
    if before != after:
        raise ValueError("build or profile changed during capture")
    # The original eight-build records have bare fingerprints. Never
    # infer a smaller profile from a truncated historical record.
    profile = "full"
    if set(before) == {"profile", "builds"}:
        profile, before = before["profile"], before["builds"]
    if profile not in PROFILES:
        raise ValueError("unknown profile")
    names = PROFILES[profile]
    if (sorted(before) != files(names) or
            any(not re.fullmatch("[a-f0-9]{64}", digest) for digest in before.values())):
        raise ValueError("missing or changed build")
    if "trim" in names and before["self/Http11.dll"] == before["trim/Http11.dll"]:
        raise ValueError("missing trimmed library")
    trials = {name: [] for name in names}
    for row, (number, name) in zip(rows, plan(profile), strict=True):
        if (row["round"], row["server"], row["clients"]) != (number, name, SIZE):
            raise ValueError("wrong round, deployment or socket count")
        check(row)
        if row["status"] == "ok":
            if any(type(row[key]) is not int or row[key] <= 0
                   for key in ("ready_kib", "after_kib", "delay_ns")) or row["delay_ns"] < 10**9:
                raise ValueError("invalid startup or post-close sample")
        trials[name].append(row)
    return before, trials


def report(trials):
    failed = [(name, t["round"], t["status"]) for name, group in trials.items()
              for t in group if t["status"] != "ok"]
    if failed:
        print("Incomplete trials", failed)
        return 1
    print(sum(t["checked"] for group in trials.values() for t in group), "measured GETs")
    print("PSS MiB     ready    PUT   warm   peak    end   +1s")
    for name, group in trials.items():
        values = [(t["ready_kib"], t["idle_kib"], t["warm_kib"],
                   max(t["warm_kib"], t["end_kib"], *t["samples_kib"]),
                   t["end_kib"], t["after_kib"]) for t in group]
        print(f"{name:<10}", *(f"{median(col)/1024:6.2f}" for col in zip(*values)))
    print("build       GET/s CPU-us release-p50-ms release-p99-ms dispatch-p99-ms exchange-p99-ms")
    for name, group in trials.items():
        print(f"{name:<10}", *(round(median(col), 2) for col in zip(*(metrics(t)[:6] for t in group))))
    print("build full-overlap-waves max-waiters trials-without-interior-samples")
    for name, group in trials.items():
        peaks = [count for row in group for count in row["peak_waiters"]]
        print(name, peaks.count(SIZE), max(peaks), sum(not row["samples_kib"] for row in group))
    if len(trials) == 1:
        return 0
    print("Paired ratios, median [min, max], count below 1")
    for name, base in (("repeat", "shared"), ("self", "shared"), ("trim", "self"),
                       ("aot", "shared"), ("aot", "nginx")):
        if name not in trials or base not in trials:
            continue
        for key in ("ready_kib", "end_kib", "after_kib", "cpu_ns", "wall_ns", "release_us"):
            def value(t):
                return t[key][1] if key == "release_us" else t[key]
            ratios = [value(a) / value(b) for a, b in zip(trials[name], trials[base], strict=True)]
            print(f"{name}/{base} {key} {median(ratios):.3f} "
                  f"[{min(ratios):.3f}, {max(ratios):.3f}] {sum(r < 1 for r in ratios)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, nargs="?", default=HERE / "trials.jsonl")
    with parser.parse_args().input.open() as stream:
        _, trials = read(stream)
        raise SystemExit(report(trials))
