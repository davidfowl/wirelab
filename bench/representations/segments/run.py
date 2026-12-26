"""Loopback comparison on existing checked endpoint workloads."""
import argparse
import csv
from functools import partial
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from bench.representations.classification.run import drive_get, fields, pinned, run

CASES = {
    "serial": ["small", "many", "wide", "one", "large", "fixed", "echo"],
    "split": ["near", "long"],
    "controls": ["fixed", "echo", "large"],
    "pipeline": ["small", "many", "long"],
}


def allocation(root):
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["case", "pair", "build", "bytes_per_exchange"])
    for pair in range(2):
        for case in CASES["serial"]:
            for build in (("after", "before") if pair else ("before", "after")):
                dll = root / "meter" / build / "csharp/Example.dll"
                with TemporaryDirectory() as temp, (Path(temp) / "log").open("w+b") as log:
                    env = dict(os.environ, DOTNET_TieredCompilation="0")
                    with run.server(["dotnet", dll, str(run.PORT)], run.PORT, env=env, stderr=log):
                        run.drive(case, 81)
                    log.seek(0)
                    writer.writerow([case, pair, build, round(int(log.read()) / 4096, 2)])
                    sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=[*CASES, "alloc"])
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--rounds", type=int, default=64)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("use assertions and positive counts")
    fields()
    run.PORT = 19676
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    if args.mode == "alloc":
        allocation(args.output)
    else:
        if args.mode in ("pipeline", "split"):
            run.drive = partial(drive_get, split=args.mode == "split")
        run.compare(args.output / "before", args.output / "after", ["csharp"],
                    CASES[args.mode], 6, args.rounds)
