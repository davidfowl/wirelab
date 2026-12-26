"""Check progress with the same runtime settings as the latency trials."""
import argparse
import csv
from pathlib import Path
import sys

from bench.csharp import dispatch
from conformance.run import equal

from .run import setting

PEERS, WINDOW_MS = 8, 2000


def validate(rows, handoff=False):
    runtimes = ("handoff",) if handoff else ("default", "nospin", "inline")
    expected = ((runtime, phase, wait) for runtime in runtimes
                for phase in dispatch.PHASES for wait in ("async", "sync"))
    for row, key in zip(rows, expected, strict=True):
        label = " ".join(key)
        equal((row["runtime"], row["phase"], row["wait"]), key, "dispatch trial")
        equal(int(row["window_ms"]), WINDOW_MS, "unchanged window")
        equal(int(row["probes"]), PEERS, "probe count")
        inline = row["runtime"] == "inline"
        equal(int(row["pool"]), int(not inline), f"{label} pool callback")
        stalled = inline and row["wait"] == "sync"
        equal(int(row["complete"]), 0 if stalled else PEERS, f"{label} completions before release")
        equal(int(row["pending"]), PEERS if stalled else 0, f"{label} pending before release")


def check(binary, handoff=False):
    runtimes = ("handoff",) if handoff else ("default", "nospin", "inline")
    rows = []
    writer = None
    for runtime in runtimes:
        with setting(runtime):
            for phase in dispatch.PHASES:
                for wait in ("async", "sync"):
                    # The outer setting supplies the overrides. Use the ordinary
                    # command inside measure so nothing else changes at launch.
                    row = dispatch.measure(binary, "default", phase, wait, PEERS, WINDOW_MS)
                    row["runtime"] = runtime
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    sys.stdout.flush()
                    rows.append(row)
    # Retain all rows even on a progress miss. The original probe also
    # checks every reply, EOF and recovery after release.
    validate(rows, handoff)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", help="Release Checks.dll, omit to replay")
    parser.add_argument("--handoff", action="store_true")
    args = parser.parse_args()
    if args.binary:
        check(args.binary.resolve(), args.handoff)
    else:
        name = "handoff-dispatch.csv" if args.handoff else "dispatch.csv"
        with Path(__file__).with_name(name).open() as samples:
            validate(csv.DictReader(samples), args.handoff)
        print("All callback observations match")
