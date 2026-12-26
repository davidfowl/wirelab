"""Run the original 24-client workload with opt-in application receipts."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from ..run import CLIENTS, roll
from .record import Recorder


def binaries(name, old, new):
    commands, builds = {}, {}
    for tag, binary in (("o", old), ("n", new)):
        dotnet = name == "C#"
        commands[tag] = (["dotnet"] if dotnet else []) + [str(binary.resolve(strict=True))]
        files = [binary, binary.with_name("Http11.dll")] if dotnet else [binary]
        builds[tag] = [sha256(f.read_bytes()).hexdigest() for f in files]
    return commands, builds


def capture(name, old, new, swaps, path):
    if name == "C#" and os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise ValueError("use DOTNET_PROCESSOR_COUNT=2")
    commands, builds = binaries(name, old, new)
    observer = Recorder()
    with path.open("x") as output:
        rows, missed = asyncio.run(roll(name, commands, swaps, lambda row: print(row, file=sys.stderr, flush=True),
                                        inherited=True, receipts=observer))
        if binaries(name, old, new)[1] != builds:
            missed.append("executable changed during run")
        data = dict(server=name, swaps=swaps, clients=CLIENTS, builds=builds,
                    missed=missed, rows=rows, **observer.data())
        # One line per observation keeps individual requests inspectable.
        for key, value in data.items():
            if key in ("rows", "connections", "attempts", "processes"):
                for number, row in enumerate(value, 1):
                    print(json.dumps([key, number, row], separators=(",", ":")), file=output)
            else:
                print(json.dumps([key, value], separators=(",", ":")), file=output)
    from .replay import summary
    summary(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=["C#", "Blood", "Rattle"])
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--swaps", type=int, default=20)
    args = parser.parse_args()
    if args.swaps < 2:
        parser.error("need at least one replacement and rollback")
    capture(args.server, args.old, args.new, args.swaps, args.archive)
