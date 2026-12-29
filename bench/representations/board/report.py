"""Replay the complete checked schedule. Times are per request, memory per process."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from .run import CASES, repeat_schedule, schedule


def positive(n):
    return type(n) is int and n > 0


def validate(rows, repeat=None):
    builds = {}
    trials = list(schedule())
    if repeat is not None:
        rows = rows + repeat
        trials.extend(repeat_schedule())
    for row, trial in zip(rows, trials, strict=True):
        _, name, lang, arm = trial
        if tuple(row[k] for k in ("batch", "case", "lang", "arm")) != trial:
            raise ValueError("schedule")
        if row["counts"] != CASES[name] or not all(map(positive, row["counts"].values())):
            raise ValueError("counts")
        key = lang, arm == "candidate"
        for identity, digest in ((key, row["build"]), ("client", row["client"])):
            if not re.fullmatch("[0-9a-f]{64}", digest) or builds.setdefault(identity, digest) != digest:
                raise ValueError("binary changed")
        if lang == "probe":
            stages = [row[k] for k in ("warm", "held", "collected")]
            for stage in stages:
                gc = stage["collections"]
                if (not positive(stage["used"]) or not positive(stage["allocated"]) or
                        len(gc) != 3 or any(type(n) is not int or n < 0 for n in gc)):
                    raise ValueError("probe reading")
            for before, after in zip(stages, stages[1:]):
                if (after["allocated"] <= before["allocated"] or
                        any(a > b for a, b in zip(before["collections"], after["collections"]))):
                    raise ValueError("counter reversal")
            if stages[2]["collections"][2] - stages[1]["collections"][2] < 2:
                raise ValueError("missing full collections")
        else:
            for field in ("held", "drained"):
                rss, pss = row[field]
                if not positive(pss) or not positive(rss) or rss < pss:
                    raise ValueError("memory")
            if (not all(positive(row[k]) for k in ("cpuNs", "WallNs", "P50Ns", "P99Ns")) or
                    not row["P50Ns"] <= row["P99Ns"] <= row["WallNs"]):
                raise ValueError("timing")
    if len(set(builds.values())) != len(builds):
        raise ValueError("identical variants")


def values(row):
    if row["lang"] == "probe":
        return ((row["held"]["allocated"] - row["warm"]["allocated"]) / 3600,
                row["collected"]["used"] / 1024)
    return (row["cpuNs"] / 3.6e6, 3.6e12 / row["WallNs"], row["P50Ns"] / 1000,
            row["P99Ns"] / 1000, *row["held"], *row["drained"])


def compare(triples):
    # The center and gap both use the arithmetic mean of the two stock runs.
    effects, gaps = [], []
    for left, right, candidate in triples:
        center = (left + right) / 2
        effects.append(100 * (candidate - center) / center)
        gaps.append(100 * abs(left - right) / center)
    return median(effects), median(gaps)


def report(rows):
    for lang in ("csharp", "rattle", "blood", "probe"):
        if not any(r["lang"] == lang for r in rows):
            continue
        print(lang)
        if lang == "probe":
            print("case arm allocated_B/req post_GC_KiB")
        else:
            print("case arm CPU_us req/s p50_us p99_us held_RSS_PSS_KiB drained_RSS_PSS_KiB")
        for name in CASES:
            group = {(r["batch"], r["arm"]): values(r) for r in rows
                     if r["lang"] == lang and r["case"] == name}
            if not group:
                continue
            for arm in ("stock", "candidate"):
                points = [v for (_, label), v in group.items() if (label == "candidate") == (arm == "candidate")]
                if points:
                    print(name, arm, *(f"{median(column):.2f}" for column in zip(*points)))
            if lang in ("csharp", "rattle"):
                ratios = []
                for field in range(len(group[1, "stock"])):
                    change, gap = compare((group[i, "stock"][field], group[i, "repeat"][field],
                                           group[i, "candidate"][field]) for i in range(1, 7))
                    ratios.append(f"{change:+.2f}/{gap:.2f}")
                print(name, "effect%/gap%", *ratios)


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=Path)
    parser.add_argument("repeat", type=Path, nargs="?")
    args = parser.parse_args()
    rows = read(args.trials)
    repeat = read(args.repeat) if args.repeat else None
    validate(rows, repeat)
    report(rows)
    if repeat is not None:
        print("Eight GETs in reverse order")
        report(repeat)
