"""Compare .NET garbage collector settings on the C# store and on Kestrel.

Usage: python -m bench.csharp.collector.run --rounds 7 > trials.csv
Build both stores first. Pin the run to four CPUs with taskset, like bench.scale.
"""
import argparse
import csv
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

import bench.scale.run as scale
from bench.library import memory

# The environment wins over the setting in the application's runtimeconfig.json.
WORKSTATION = {"DOTNET_gcServer": "0"}
ADAPTIVE = {"DOTNET_gcServer": "1", "DOTNET_GCDynamicAdaptationMode": "1"}
FIXED = {"DOTNET_gcServer": "1", "DOTNET_GCDynamicAdaptationMode": "0"}
SETUPS = {
    "C# workstation": ("C#", WORKSTATION),
    "C# workstation again": ("C#", WORKSTATION),
    "C# server": ("C#", ADAPTIVE),
    "C# server, not adaptive": ("C#", FIXED),
    "Kestrel workstation": ("Kestrel", WORKSTATION),
    "Kestrel server": ("Kestrel", ADAPTIVE),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--case", choices=scale.CASES, action="append")
    parser.add_argument("--setup", choices=SETUPS, action="append")
    parser.add_argument("--port", type=int, help="use another port, so that two runs can share a computer")
    args = parser.parse_args()
    for key in os.environ:
        assert not key.upper().startswith(("DOTNET_GC", "COMPLUS_GC")), f"unset {key} first"
    if args.port:
        scale.PORTS.update({"C#": args.port, "Kestrel": args.port + 1})
    # Pss shrinks when another .NET process maps the same files. Each server here is one process.
    scale.memory = lambda pid, name, field: memory(pid, name, "Rss")
    writer = None
    with tempfile.TemporaryDirectory() as folder:
        load = str(Path(folder) / "load")
        subprocess.run(["go", "build", "-o", load, "bench/scale/main.go"], check=True)
        for trial in range(1, args.rounds + 1):
            for case in args.case or scale.CASES:
                size, connections, warmup, requests = scale.CASES[case]
                order = list(args.setup or SETUPS)
                random.Random(f"{trial} {case}").shuffle(order)
                for setup in order:
                    engine, settings = SETUPS[setup]
                    os.environ.update(settings)
                    dll = "csharp/bin/Release/net11.0/Store.dll" if engine == "C#" else "kestrel/bin/Release/net11.0/Origin.dll"
                    cmd = ["dotnet", f"comparison/boundary/{dll}", str(scale.PORTS[engine])]
                    cmd = scale.command(engine, cmd, Path(folder), connections)
                    row = dict(case=case, trial=trial, setup=setup,
                               **scale.measure(engine, cmd, load, size, connections, warmup, requests, scale.HEADERS.get(case, "")))
                    for key in settings:
                        del os.environ[key]
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                    sys.stdout.flush()


if __name__ == "__main__":
    main()
