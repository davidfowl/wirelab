"""Compare two C listeners with opposite launch orders in consecutive rounds."""
import argparse
import csv
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

from bench.scale import run
from bench.scale.c17 import summarize

CASES = ("3 B", "100 open", "1000 open")


def replay(rows, pairs):
    labels = ("before", "after")
    expected = [(case, trial, label) for trial in range(1, pairs * 2 + 1)
                for case in CASES for label in (labels if trial % 2 else labels[::-1])]
    if [(r["case"], int(r["trial"]), r["server"]) for r in rows] != expected:
        raise ValueError("incomplete pairs or wrong launch order")
    return summarize(rows, pairs * 2, labels, CASES)


def paired_changes(rows, pairs):
    """Compare adjacent trials before summarizing across launch orders."""
    replay(rows, pairs)
    by_key = {(r["case"], int(r["trial"]), r["server"]): r for r in rows}
    for case in CASES:
        changes = []
        for trial in range(1, pairs * 2 + 1):
            before, after = (by_key[case, trial, label] for label in ("before", "after"))
            changes.append(tuple(float(after[key]) / float(before[key]) - 1
                                 for key in ("rps", "cpu_us_per_request", "p99_us")))
        yield case, sum(rate > 0 for rate, _, _ in changes), *map(median, zip(*changes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", nargs="?", type=Path)
    parser.add_argument("after", nargs="?", type=Path)
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--pairs", type=int, default=2)
    args = parser.parse_args()
    if args.replay:
        if args.before or args.after:
            parser.error("replay takes only a CSV")
        with args.replay.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        results = replay(rows, args.pairs)
        print("case | build | GET/s | CPU µs/GET | p99 µs | end PSS KiB")
        for case, label, rate, cpu, p99, pss in results:
            print(f"{case} | {label} | {rate:.1f} | {cpu:.3f} | {p99:.2f} | {pss:.1f}")
        print("case | faster rounds | median paired GET/s change | CPU/GET change | p99 change")
        for case, wins, rate, cpu, p99 in paired_changes(rows, args.pairs):
            print(f"{case} | {wins}/{2 * args.pairs} | {rate:+.1%} | {cpu:+.1%} | {p99:+.1%}")
        return
    if not args.before or not args.after or args.pairs < 1 or args.before.samefile(args.after):
        parser.error("use two distinct binaries and at least one pair of rounds")
    binaries = [("before", args.before.resolve()), ("after", args.after.resolve())]
    run.PORTS["C17"] = 18128
    writer = None
    with tempfile.TemporaryDirectory() as tmp:
        load = str(Path(tmp) / "load")
        subprocess.run(["go", "build", "-o", load, "bench/scale/main.go"], check=True)
        for trial in range(1, 2 * args.pairs + 1):
            for case in CASES:
                size, count, warmup, requests = run.CASES[case]
                for label, binary in binaries:
                    cmd = run.command("C17", [str(binary), "--scale", "18128"], None, count)
                    row = dict(case=case, trial=trial, server=label, body_bytes=size, connections=count,
                               **run.measure("C17", cmd, load, size, count, warmup, requests))
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    sys.stdout.flush()
            binaries.reverse()


if __name__ == "__main__":
    main()
