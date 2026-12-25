"""Validate the launch plan independently before comparing buffered CPU costs."""
import argparse
from collections import Counter, defaultdict
import csv
from pathlib import Path
from statistics import median

BUILDS = ("candidate", "parent", "candidate2", "parent2")
MODES = ("isolated", "mixed")
WINDOWS = (range(1, 9), range(21, 33))
COUNTERS = "managed_bytes cpu_ticks wall_ticks gen0 gen1 gen2 pause_ticks methods jit_ticks".split()
COLUMNS = "group workload position build trial width requests".split() + COUNTERS


def read(file):
    reader = csv.DictReader(file)
    if reader.fieldnames != COLUMNS:
        raise ValueError(f"Wrong sample columns: {reader.fieldnames}")
    samples = []
    positions = Counter()
    for group in range(1, 9):
        for workload in (MODES if group % 2 else MODES[::-1]):
            seen = set()
            for position in range(1, 5):
                build = None
                for trial in range(1, 33):
                    widths = (0,) if workload == "isolated" else (0, 256) if trial % 2 else (256, 0)
                    for width in widths:
                        row = next(reader, None)
                        if not row or None in row or None in row.values():
                            raise ValueError(f"Missing or malformed sample at line {reader.line_num}")
                        if build is None:
                            build = row["build"]
                        for key in row.keys() - {"workload", "build"}:
                            row[key] = int(row[key])
                        expected = group, workload, position, build, trial, width, 1024
                        if tuple(row[k] for k in COLUMNS[:7]) != expected or build not in BUILDS:
                            raise ValueError(f"Unexpected interval at line {reader.line_num}")
                        if any(row[k] <= 0 for k in COUNTERS[:3]) or any(row[k] < 0 for k in COUNTERS[3:]):
                            raise ValueError(f"Invalid counters at line {reader.line_num}")
                        samples.append(row)
                seen.add(build)
                positions[workload, build, position] += 1
            if seen != set(BUILDS):
                raise ValueError(f"Missing repeat in {group} {workload}")
    if len(positions) != 32 or set(positions.values()) != {2} or next(reader, None) is not None:
        raise ValueError("Unbalanced or extra launches")
    return samples


def paired(cpu):
    """Average two launch medians per revision. Negative means more CPU in the candidate."""
    c, p, c2, p2 = (median(cpu[name]) for name in BUILDS)
    return (p + p2 - c - c2) / 2, abs(c - c2), abs(p - p2)


def beyond_gaps(groups):
    return sum(-delta > max(a, b) for delta, a, b in groups)


def summarize(rows, workload, window):
    selected = [r for r in rows if r["workload"] == workload and r["trial"] in window and r["width"] == 0]
    cpu = defaultdict(lambda: defaultdict(list))
    for r in selected:
        cpu[r["group"]][r["build"]].append(r["cpu_ticks"] / (10 * r["requests"]))
    groups = [paired(values) for values in cpu.values()]
    difference, candidate, parent = (median(values) for values in zip(*groups))
    slower = sum(d < 0 for d, _, _ in groups)
    beyond = beyond_gaps(groups)
    print(f"{workload} trials {window[0]}-{window[-1]}: {difference:+.3f} us/request, "
          f"gaps {candidate:.3f} / {parent:.3f}, slower {slower}/8, beyond both {beyond}/8, "
          f"repeatable increase: {beyond >= 6}")
    for revision in ("parent", "candidate"):
        part = [r for r in selected if r["build"].removesuffix("2") == revision]
        allocated = [r["managed_bytes"] / r["requests"] for r in part]
        totals = {key: sum(r[key] for r in part) for key in COUNTERS}
        print(f"  {revision}: {len(part)} intervals, bytes/request {min(allocated):.3f}..{max(allocated):.3f}, "
              f"collections {totals['gen0']}/{totals['gen1']}/{totals['gen2']}, "
              f"pause {totals['pause_ticks']/10000:.2f} ms, methods {totals['methods']}, "
              f"JIT {totals['jit_ticks']/10000:.2f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("samples", type=Path, nargs="?", default=Path(__file__).with_name("samples.csv"))
    with parser.parse_args().samples.open() as file:
        samples = read(file)
    for mode in MODES:
        for trials in WINDOWS:
            summarize(samples, mode, trials)
