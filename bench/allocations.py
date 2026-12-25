"""Alternate the .NET 11 baseline and current builds on identical, validated requests."""
import argparse
import csv
import io
import os
from pathlib import Path
import subprocess
import sys

from bench.library import PORTS, measure
from comparison.boundary.run import HERE

ROOT = Path(__file__).resolve().parents[1]
CONFIG = "bin/Release/net11.0"


def probe(dll, rounds, scans=False):
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    args = ["--scans"] if scans else []
    data = subprocess.check_output(["dotnet", dll, *args, str(rounds)], text=True, env=env, timeout=180)
    rows = list(csv.DictReader(io.StringIO(data)))
    expected = ["links", "wide", "many", "split"]
    if scans:
        expected += ["long-name", "long-target", "escaped", "absolute", "long-reply"]
    if [row["workload"] for row in rows] != expected:
        raise ValueError("Incomplete workload")
    for row in rows:
        total = sum(int(row[k]) for k in ("receive_alloc", "handler_alloc", "send_alloc", "other_alloc"))
        if total != int(row["total_alloc"]) or int(row["requests"]) != rounds * 64:
            raise ValueError("Inconsistent request or allocation count")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="directory with the baseline probe and store DLLs")
    parser.add_argument("--scans", action="store_true", help="include long fields, request targets and escapes")
    parser.add_argument("--socket", action="store_true", help="run the loopback store instead of the inline probe")
    parser.add_argument("--wide", action="store_true", help="add a 4096-byte field to the socket trial")
    parser.add_argument("--trials", type=int, default=6)
    parser.add_argument("--rounds", type=int, default=128)
    args = parser.parse_args()
    if not __debug__ or min(args.trials, args.rounds) < 1:
        parser.error("use positive counts without -O")
    if args.scans and args.socket:
        parser.error("--scans requires the inline probe")
    if args.wide and not args.socket:
        parser.error("--wide requires --socket")
    fields = b"X-Pad: " + b"a" * 4096 + b"\r\n" if args.wide else b""
    current = HERE / "csharp" if args.socket else ROOT / "bench/csharp"
    dll = "Store.dll" if args.socket else "AllocationProbe.dll"
    builds = [("before", args.before / dll), ("after", current / CONFIG / dll)]
    writer = None
    sizes = {}
    for i in range(args.trials):
        for label, path in builds:
            if args.socket:
                cmd = ["dotnet", str(path), str(PORTS["C#"])]
                rows = [dict(warmup=2048, **measure("C#", cmd, 32, args.rounds, fields=fields))]
            else:
                rows = probe(path, args.rounds, args.scans)
            for result in rows:
                if not args.socket:
                    key = result["workload"]
                    size = result["read_bytes"], result["write_bytes"]
                    if args.scans:
                        size += (result["writes"],)
                    if sizes.setdefault(key, size) != size:
                        raise ValueError(f"Different I/O counts for {key}")
                row = dict(server=label, trial=i + 1, **result)
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()
        builds.reverse()


if __name__ == "__main__":
    main()
