"""Compare per-process p99 and CPU deltas in alternating before/after server trials."""
import argparse
import contextlib
import csv
from dataclasses import dataclass
import io
from pathlib import Path
from statistics import median

from bench.paired.report import report
from bench.paired.run import BUILDS, LANES, SIZES


@dataclass(frozen=True)
class Pair:
    trial: int
    first: str
    before_ns: int
    after_ns: int
    cpu_us: float

    @property
    def delta_ns(self):
        return self.after_ns - self.before_ns

    @property
    def percent(self):
        return self.delta_ns * 100 / self.before_ns


def read_pairs(rows):
    rows = list(rows)
    if {row["server"] for row in rows} != set(BUILDS):
        raise ValueError("expected a before/after server CSV")
    # The standard report checks counters, sample sizes, order and the full matrix.
    with contextlib.redirect_stdout(io.StringIO()):
        report(rows)
    groups = {}
    for row in rows:
        key = int(row["lanes"]), int(row["body_bytes"]), int(row["trial"])
        groups.setdefault(key, {})[row["server"]] = row
    pairs = {(lanes, size): [] for lanes in LANES for size in SIZES}
    requests = int(rows[0]["requests"])
    for (lanes, size, trial), group in sorted(groups.items()):
        before, after = group["before"], group["after"]
        cpu = (int(after["cpu_ns"]) - int(before["cpu_ns"])) / requests / 1000
        pair = Pair(trial, next(iter(group)), int(before["p99_ns"]), int(after["p99_ns"]), cpu)
        pairs[lanes, size].append(pair)
    return int(rows[0]["warmup"]), requests, pairs


def summarize(pairs):
    n = len(pairs)
    before = median(p.before_ns for p in pairs) / 1000
    after = median(p.after_ns for p in pairs) / 1000
    delta = median(p.delta_ns for p in pairs) / 1000
    percent = median(p.percent for p in pairs)
    absolute = median(abs(p.delta_ns) for p in pairs) / 1000
    cpu = median(p.cpu_us for p in pairs)
    return (f"{before:.1f} → {after:.1f} | {delta:+.1f} | {percent:+.1f}% | {absolute:.1f} | "
            f"{sum(p.delta_ns < 0 for p in pairs)}/{n} | {cpu:+.2f} | {sum(p.cpu_us < 0 for p in pairs)}/{n}")


def table(title, run, show_pairs=False):
    warmup, requests, groups = run
    print(f"### {title}\n\n{warmup:,} warmups and {requests:,} measured GETs per process.\n")
    print("| Lanes | Body B | First | p99 before → after µs | Δ p99 µs | Δ p99 % | Absolute Δ p99 µs "
          "| Lower p99 | Δ CPU µs/GET | Lower CPU |")
    print("| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for (lanes, size), pairs in groups.items():
        for first in ("all", *BUILDS):
            subset = pairs if first == "all" else [p for p in pairs if p.first == first]
            print(f"| {lanes} | {size:,} | {first} | {summarize(subset)} |")
    print()
    if show_pairs:
        print("| Lanes | Body B | Trial | First | p99 before → after µs | Δ p99 µs | Δ p99 % | Δ CPU µs/GET |")
        print("| ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |")
        for (lanes, size), pairs in groups.items():
            for p in pairs:
                print(f"| {lanes} | {size:,} | {p.trial} | {p.first} | {p.before_ns/1000:.1f} → "
                      f"{p.after_ns/1000:.1f} | {p.delta_ns/1000:+.1f} | {p.percent:+.1f}% | {p.cpu_us:+.2f} |")
        print()


def load(path):
    with path.open() as file:
        return read_pairs(csv.DictReader(file))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="before/after run")
    parser.add_argument("--control", type=Path, help="same-build run with before/after labels")
    parser.add_argument("--pairs", action="store_true", help="also show individual paired observations")
    args = parser.parse_args(argv)
    try:
        run = load(args.csv)
        control = load(args.control) if args.control else None
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print("Each p99 describes one process. Summary columns show medians. Changes are computed within each "
          "pair as after minus before, with percentages relative to before. Counts show pairs where after "
          "was strictly lower.\n")
    table(args.csv.name, run, args.pairs)
    if control:
        print("The supplied A/A control uses the same labels for two launches of one build. "
              "Verify build identity separately. The CSV contains no binary hashes.\n")
        if run[:2] != control[:2]:
            print("Warmup or measured request counts differ between the runs.\n")
        table(f"A/A control ({args.control.name})", control, args.pairs)


if __name__ == "__main__":
    main()
