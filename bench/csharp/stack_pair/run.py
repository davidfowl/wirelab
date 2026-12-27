"""One shuffled round, with the unchanged scale driver and matched copies."""
import argparse
import json
import os
from pathlib import Path
import random

from bench.scale.copy_path.run import run, digest, PORTS, server, store, CASES
from bench.scale.run import SPARE

CLIENT = "5284cc32acc2da117feca8cd129cf3fedd155e36a323df798a40e642021b2f53"
SHAPES = ("3 B", "64 KiB")
MODES = ("stock", "stack")


def plan():
    rng = random.Random(296)
    for trial in range(1, 7):
        for shape in SHAPES if trial % 2 else SHAPES[::-1]:
            for copy in (1, 2):
                for mode in rng.sample(MODES, 2):
                    yield trial, shape, copy, mode


def pins(root, client):
    ids = {"client": digest(client)}
    for mode in MODES:
        ids[mode] = digest(root / mode / "Http11.dll")
        for file in ("Store.dll", "Store.runtimeconfig.json", "Store.deps.json"):
            value = digest(root / mode / file)
            if ids.setdefault(file, value) != value:
                raise ValueError("different host")
    if ids["client"] != CLIENT or ids["stack"] == ids["stock"]:
        raise ValueError("build identity")
    return ids


def capture(root, client, number):
    ids = pins(root, client)
    port = PORTS["C#"]
    for trial, shape, copy, mode in plan():
        if trial != number:
            continue
        size, connections, warm, _ = CASES[shape]
        command = ["dotnet", str(root / mode / "Store.dll"), str(port), str(connections + SPARE)]
        with server(command, port) as proc:
            store(port, (bytes(range(256)) * (1 + size // 256))[:size])
            stats = run(client, port, proc.pid, False, workload=CASES[shape])
            if proc.poll() is not None:
                raise RuntimeError("server stopped")
        if pins(root, client) != ids:
            raise ValueError("changed build")
        print(json.dumps(dict(trial=trial, shape=shape, copy=copy, mode=mode, ids=ids,
                              warm=warm, **stats), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("client", type=Path)
    parser.add_argument("trial", type=int, choices=range(1, 7))
    args = parser.parse_args()
    if not __debug__ or os.environ.get("DOTNET_TieredCompilation") != "0":
        parser.error("use assertions and DOTNET_TieredCompilation=0 to keep tier changes off the timed path")
    capture(args.root.resolve(), args.client.resolve(), args.trial)
