"""Check workload identity, then compare matched upload intervals."""
import argparse
import csv
from pathlib import Path
from statistics import median

from measure import BUILDS, GROUPS, OFFSETS, TRIALS, WIDTHS, read_counts, schedule


def intervals(path, builds=BUILDS):
    with path.open() as file:
        rows = csv.DictReader(file)
        for group, tier, position, name in schedule(builds):
            for trial in range(1, TRIALS[tier] + 1):
                for offset in OFFSETS:
                    width = WIDTHS[(trial - 1 + offset) % 4]
                    row = next(rows, None)
                    if not row or (int(row["group"]), row["tier"], int(row["position"]), row["build"],
                                   int(row["trial"]), int(row["width"]), int(row["requests"])) != (
                            group, tier, position, name, trial, width, 1024):
                        raise ValueError(f"Bad interval in group {group} {tier} {name} trial {trial}: {row}")
                    if any(int(row[k]) <= 0 for k in ("managed_bytes", "cpu_ticks", "wall_ticks")):
                        raise ValueError(row)
                    if any(int(row[k]) < 0 for k in ("gen0", "gen1", "gen2", "pause_ticks", "methods", "jit_ticks")):
                        raise ValueError(row)
                    yield row
        if next(rows, None) is not None:
            raise ValueError("Unexpected intervals")


def comparison(values):
    # Compare the mean of the two independent launch medians for each DLL.
    signal, clock, signal2, clock2 = values
    return ((clock + clock2 - signal - signal2) / 2, abs(signal - signal2), abs(clock - clock2))


def extra_cost(cpu, pulls, width, builds=BUILDS):
    """Within-process width differences, per additional data pull, in ns."""
    scale = 1000 / (pulls[width] - pulls[8192])
    return [comparison([(cpu[g, b, width] - cpu[g, b, 8192]) * scale for b in builds])
            for g in range(1, GROUPS + 1)]


def describe(label, groups):
    change, signal, clock = zip(*groups)
    above = sum(delta > max(a, b) for delta, a, b in groups)
    below = sum(-delta > max(a, b) for delta, a, b in groups)
    print(f"{label:18} change {median(change):+8.3f}   gaps {median(signal):7.3f} {median(clock):7.3f}"
          f"   higher {sum(x > 0 for x in change)}/{GROUPS}   above both {above}/{GROUPS}   below both {below}/{GROUPS}")


def summarize(rows, pulls, tier, last, builds=BUILDS):
    by_process = {}
    active = set()
    collections = [0, 0, 0]
    allocations = {}
    for row in rows:
        if row["tier"] != tier or int(row["trial"]) <= TRIALS[tier] - last:
            continue
        group, name, width = int(row["group"]), row["build"], int(row["width"])
        n = int(row["requests"])
        by_process.setdefault((group, name, width), []).append(int(row["cpu_ticks"]) / (10 * n))
        allocations.setdefault((name.removesuffix("2"), width), set()).add(int(row["managed_bytes"]) / n)
        if int(row["methods"]) or int(row["jit_ticks"]):
            active.add((group, name))
        for gen in range(3):
            collections[gen] += int(row[f"gen{gen}"])
    print(f"\n{tier} trials {TRIALS[tier]-last+1}–{TRIALS[tier]}  JIT active {len(active)}/{4*GROUPS}"
          f"  collections {collections}")
    cpu = {k: median(v) for k, v in by_process.items()}
    for width in WIDTHS:
        pairs = [[cpu[g, name, width] for name in builds] for g in range(1, GROUPS + 1)]
        label = f"{width} B" if width else "buffered"
        describe(f"{label} µs/request", [comparison(p) for p in pairs])
        for i, name in enumerate(builds[:2]):
            managed = allocations[name, width]
            print(f"  {name:6} CPU {median((p[i]+p[i+2])/2 for p in pairs):7.3f}"
                  f"  bytes/request {min(managed):g}–{max(managed):g}")
    for width in (256, 1024):
        groups = extra_cost(cpu, pulls, width, builds)
        describe(f"{width} B ns/extra pull", groups)
        if width == 256:
            print(f"  group      change  {builds[0]} gap   {builds[1]} gap")
            for g, (change, signal, clock) in enumerate(groups, 1):
                print(f"  {g:5} {change:11.3f} {signal:11.3f} {clock:11.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=Path(__file__).resolve().parent)
    directory = parser.parse_args().directory
    pulls = read_counts(directory / "counts.csv")
    rows = list(intervals(directory / "samples.csv"))
    print(f"{len(rows)} intervals, data pulls per request {pulls}")
    for tier, total in TRIALS.items():
        summarize(rows, pulls, tier, 12)
        summarize(rows, pulls, tier, total)
