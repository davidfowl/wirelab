"""Run the mixed soak for an hour or more on one process, to see whether quiet memory levels off.

The limits are those of bench.soak.run, but the servers run as we ship them. A
missed limit does not stop the run. Kestrel and Go take the same traffic for
comparison. They have no memory plan of ours to keep.
"""
import argparse
import csv
import math
from pathlib import Path

from . import run

PERIODS = 120
# The defaults of Blood and Rattle. bench.soak.run gives them 64, one for each
# lane, from when a client that says nothing still held a worker (#270). C# has
# no workers. The number is its limit on connections.
WORKERS = {"C#": run.WORKERS, "C# AOT": run.WORKERS, "Blood": 8, "Rattle": 8}
# We recommend publishing with Native AOT. "C#" is the build of the nightly
# soak, with .NET's compiler in the process.
AOT = str(run.HERE / "csharp/bin/aot/Probe")
# "How much memory does a server need?" in spec/CONNECTIONS.md.
AOT_KIB_BESIDES_HEAP = 32 << 10
RATTLE_KIB_PER_WORKER = 1024
RATTLE_KIB_BESIDES = 6 * 1024
PEERS = {
    "Kestrel": ["dotnet", str(run.HERE / "peers/kestrel/bin/Release/net11.0/Kestrel.dll")],
    "Go": [str(run.HERE / "peers/go/soak")],
}


def quarters(rows):
    """The highest quiet memory in each quarter. A leak keeps rising to the last."""
    size = len(rows) // 4
    return [max(row["quiet_kib"] for row in rows[i * size:(i + 1) * size]) for i in range(4)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=[*run.SERVERS, "C# AOT", *PEERS])
    parser.add_argument("csv", type=Path)
    parser.add_argument("--periods", type=int, default=PERIODS)
    parser.add_argument("--workers", type=int, help="default: as we ship the server")
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    if args.periods < 4:
        parser.error("needs at least 4 periods")
    run.WORKERS = args.workers or WORKERS.get(args.server, run.WORKERS)
    run.SERVERS.update(PEERS, **{"C# AOT": [AOT]})
    run.POOL_THREADS["C# AOT"] = run.POOL_THREADS["C#"]
    run.POOL_PERIODS["C# AOT"] = run.POOL_PERIODS["C#"]
    # Both runtimes add threads as they need them.
    run.POOL_THREADS.update(dict.fromkeys(PEERS, run.WORKERS))
    run.PLAN_KIB = {**run.PLAN_KIB, "Rattle": lambda empty: empty + RATTLE_KIB_BESIDES + run.WORKERS * RATTLE_KIB_PER_WORKER + (run.BUDGET >> 10),
                     "C# AOT": lambda empty: (run.HEAP_LIMIT >> 10) + AOT_KIB_BESIDES_HEAP,
                     **dict.fromkeys(PEERS, lambda empty: math.inf)}
    print(f"{args.server} with {run.WORKERS} {'workers' if args.server in ('Blood', 'Rattle') else 'connections'}", flush=True)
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
