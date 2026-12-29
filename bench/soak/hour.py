"""Run the mixed soak for an hour or more on one process, to see whether quiet memory levels off.

The limits are those of bench.soak.run, but the servers run as we ship them. A
missed limit does not stop the run.
"""
import argparse
import csv
from pathlib import Path

from . import run

PERIODS = 120
# The defaults of Blood and Rattle. bench.soak.run gives them 64, one for each
# lane, from when a client that says nothing still held a worker (#270). C# has
# no workers. The number is its limit on connections.
WORKERS = {"C#": run.WORKERS, "Blood": 8, "Rattle": 8}
# "How much memory does a server need?" in spec/CONNECTIONS.md.
RATTLE_KIB_PER_WORKER = 1024


def quarters(rows):
    """The highest quiet memory in each quarter. A leak keeps rising to the last."""
    size = len(rows) // 4
    return [max(row["quiet_kib"] for row in rows[i * size:(i + 1) * size]) for i in range(4)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--periods", type=int, default=PERIODS)
    parser.add_argument("--workers", type=int, help="default: as we ship the server")
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    if args.periods < 4:
        parser.error("needs at least 4 periods")
    run.WORKERS = args.workers or WORKERS[args.server]
    run.PLAN_KIB = {**run.PLAN_KIB, "Rattle": lambda empty: empty + run.WORKERS * RATTLE_KIB_PER_WORKER + (run.BUDGET >> 10)}
    print(f"{args.server} with {run.WORKERS} {'connections' if args.server == 'C#' else 'workers'}", flush=True)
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
