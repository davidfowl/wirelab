"""Remove only the post-write pool check from the reuse experiment."""
import argparse
import csv
from pathlib import Path
import shutil

from conformance.run import equal
from ..dispatch import PEERS, WINDOW_MS
from .build import BACK, HERE, RETURN, build_probe, changes
from .pressure.run import measure, PAYLOAD


def validate(rows):
    for row, wait in zip(rows, ("async", "sync"), strict=True):
        equal((row["runtime"], row["wait"]), ("inline", wait), "control")
        equal(int(row["bytes_before_pause"]), len(PAYLOAD), "write length")
        equal(int(row["probes"]), PEERS, "other connections")
        equal(int(row["window_ms"]), WINDOW_MS, "original window")
        equal(int(row["pool"]), 0, "did not reproduce inline resumption")
        expected = PEERS if wait == "async" else 0
        equal(int(row["complete"]), expected, "completions before release")
        equal(int(row["pending"]), PEERS - expected, "pending at release")


def run(work):
    tree = work / "control"
    edits = changes("reuse")
    edits.remove(("HttpResponseBody.cs", RETURN, BACK))
    build_probe(tree, [HERE / "Program.cs.in", HERE / "Boundary.cs.in"], edits)
    for name in ("Pressure.dll", "Pressure.deps.json", "Pressure.runtimeconfig.json"):
        shutil.copy(work / "pressure" / name, tree / "publish")
    rows = []
    with (work / "control.csv").open("x", newline="") as output:
        for wait in ("async", "sync"):
            row = measure(tree / "publish/Pressure.dll", "inline", wait)
            if not rows:
                writer = csv.DictWriter(output, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            rows.append(row)
    validate(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, nargs="?")
    args = parser.parse_args()
    if args.work:
        run(args.work.resolve())
    else:
        with Path(__file__).with_suffix(".csv").open() as samples:
            validate(csv.DictReader(samples))
    print("Control reproduced inline resumption and loss of independent progress")
