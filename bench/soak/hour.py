"""Run the mixed soak for an hour or more on one process, to see whether quiet memory levels off.

The limits are those of bench.soak.run. A missed one does not stop the run.
"""
import argparse
import csv
from pathlib import Path

from . import run

PERIODS = 120


def quarters(rows):
    """The highest quiet memory in each quarter. A leak keeps rising to the last."""
    size = len(rows) // 4
    return [max(row["quiet_kib"] for row in rows[i * size:(i + 1) * size]) for i in range(4)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--periods", type=int, default=PERIODS)
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    if args.periods < 4:
        parser.error("needs at least 4 periods")
    if args.server == "Rattle" and not Path(run.SERVERS["Rattle"][0]).with_suffix(".verdict").exists():
        print("This Rattle program has no verdict. It was built with rustc, not the native compiler.", flush=True)
        run.require_native = lambda: None
    with args.csv.open("x", newline="") as stream:
        writer = None

        def record(row):
            nonlocal writer
            if writer is None:
                writer = csv.DictWriter(stream, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            stream.flush()
            print(*row.values(), sep=",", flush=True)

        rows, missed = run.soak(args.server, args.periods, args.seconds, record, resources=True)
    print(f"{args.server}: highest quiet memory in each quarter, KiB:", *quarters(rows))
    print(f"{len(missed)} missed limits", *missed, sep="\n  ")
    return int(bool(missed))


if __name__ == "__main__":
    raise SystemExit(main())
