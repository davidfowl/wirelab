"""Vary the warmup on unchanged Blood and C# stores from bd5c8d55."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from bench.scale.run import PORTS, SENDERS, command, measure

WARMUPS = (200_000, 500_000)
ENGINES = ("Blood", "C#")
OPEN = 1000
COUNT = 40_000
BLOOD = Path("comparison/boundary/blood/store")
CS = Path("comparison/boundary/csharp/bin/Release/net11.0")
INPUTS = (Path("load"), BLOOD, CS / "Store.dll", CS / "Http11.dll",
          CS / "Store.deps.json", CS / "Store.runtimeconfig.json")


def schedule():
    # Reverse each four-launch block on the next round. Each combination
    # runs earlier than every other combination in three of six rounds.
    cells = [(name, warm) for warm in WARMUPS for name in ENGINES]
    for block, order in enumerate(((0, 1, 3, 2), (2, 3, 1, 0), (1, 0, 2, 3))):
        for flip in range(2):
            for i in (order[::-1] if flip else order):
                yield block * 2 + flip, *cells[i]


def hashes(root):
    return {p.name: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in INPUTS}


def capture(root):
    if not __debug__ or SENDERS != 4:
        raise ValueError("enable assertions and use the four-sender driver")
    if os.getenv("DOTNET_gcServer") != "1" or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("request server GC and four .NET processors")
    if any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_jit", "complus_jit",
                                 "dotnet_system_net_sockets", "dotnet_startup_hooks")) for k in os.environ):
        raise ValueError("unset tier, JIT, socket and startup hook overrides")
    pins = hashes(root)
    for pair, name, warm in schedule():
        app = [str(root / BLOOD)] if name == "Blood" else ["dotnet", str(root / CS / "Store.dll")]
        cmd = command(name, [*app, str(PORTS[name])], root, OPEN)
        row = measure(name, cmd, str(root / "load"), 3, OPEN, warm, COUNT)
        if hashes(root) != pins:
            raise ValueError("a measured file changed")
        print(json.dumps(dict(pair=pair, server=name, warm=warm, sockets=OPEN, senders=SENDERS,
                              digests=pins, **row)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="built bd5c8d55 archive")
    capture(parser.parse_args().root.resolve())
