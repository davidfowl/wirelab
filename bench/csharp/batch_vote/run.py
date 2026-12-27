"""Shuffle pairs within each size. Run at most eight launches per lock hold."""
import argparse
import json
import os
from pathlib import Path
import random

from bench.csharp.cpu.runnable.clocks import GROUPS
from bench.csharp.stack_pair.run import CLIENT
from bench.scale.copy_path.run import PORTS, CASES, run, server, store
from bench.scale.run import SPARE
from .build import ARMS, digest

LOADS = {"tiny": CASES["3 B"], "large": CASES["64 KiB"], "compute": (3, 4, 1024, 4096)}


def plan():
    rng = random.Random(295)
    for trial in range(1, 7):
        for shape in rng.sample(list(LOADS), len(LOADS)):
            for copy in (1, 2):
                for arm in rng.sample(ARMS, 2):
                    yield trial, shape, copy, arm


def pins(root, client):
    ids = {"client": digest(client)}
    for arm in ARMS:
        ids[arm] = digest(root / arm / "Http11.dll")
        for kind in ("", "control"):
            path = root / arm / kind
            if digest(path / "Http11.dll") != ids[arm]:
                raise ValueError("different library")
            for file in ("Store.dll", "Store.runtimeconfig.json", "Store.deps.json"):
                value = digest(path / file)
                if ids.setdefault(kind + file, value) != value:
                    raise ValueError("different host")
    if ids["client"] != CLIENT or ids["stock"] == ids["vote"] or ids["Store.dll"] == ids["controlStore.dll"]:
        raise ValueError("build identity")
    return ids


def capture(root, client, segment, half):
    ids = pins(root, client)
    port = PORTS["C#"]
    GROUPS["HTTP watch"] = "watch"
    for i, (trial, shape, copy, arm) in enumerate(plan()):
        if i // 8 + 1 != segment or half and i % 8 // 4 + 1 != half:
            continue
        size, connections, warm, _ = LOADS[shape]
        folder = root / arm / ("control" if shape == "compute" else "")
        command = ["dotnet", str(folder / "Store.dll"), str(port), str(connections + SPARE)]
        with server(command, port) as proc:
            store(port, (bytes(range(256)) * (1 + size // 256))[:size])
            result = run(client, port, proc.pid, False, workload=LOADS[shape])
            if proc.poll() is not None:
                raise ValueError("server exit")
        if pins(root, client) != ids:
            raise ValueError("changed build")
        print(json.dumps(dict(trial=trial, shape=shape, copy=copy, arm=arm, ids=ids, warm=warm,
                              **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("client", type=Path)
    parser.add_argument("segment", type=int, choices=range(1, 10))
    parser.add_argument("--half", type=int, choices=(1, 2), help="release the host after four launches")
    args = parser.parse_args()
    if not __debug__ or any(k.lower().startswith(("dotnet_tiered", "complus_tiered",
                                                "dotnet_system_net_sockets", "bench_no_standby"))
                            for k in os.environ):
        parser.error("use assertions and the default JIT and socket settings")
    capture(args.root.resolve(), args.client.resolve(), args.segment, args.half)
