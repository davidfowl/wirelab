"""Two opposing pairs, each process kept across two windows. No telemetry in the server."""
from pathlib import Path
import os
import sys
import json

from bench.csharp.cpu.runnable.clocks import GROUPS
from bench.csharp.stack_pair.run import CLIENT
from bench.library import process_clock
from bench.scale.copy_path.run import PORTS, run, server, store
from bench.scale.run import SPARE
from .build import ARMS, digest

ORDER = ("stock", "early", "early", "stock")
WINDOWS = (1024, 8192)
COUNT, SIZE, OPEN = 4096, 65536, 4
PORT = PORTS["C#"]
HOST = ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json")


def pins(root):
    ids = {}
    for arm in ARMS:
        ids[arm] = digest(root / arm / "Http11.dll")
        for file in HOST:
            value = digest(root / arm / file)
            if ids.setdefault(file, value) != value:
                raise ValueError("host mismatch")
    if ids["early"] == ids["stock"]:
        raise ValueError("same library")
    return ids


def trial(root, arm, client, port=PORT):
    command = ["dotnet", str(root / arm / "Store.dll"), str(port), str(OPEN + SPARE)]
    with server(command, port) as proc:
        clock = process_clock(proc.pid)
        store(port, bytes(range(256)) * (SIZE // 256))
        startup = clock()
        readings = []
        for warm in WINDOWS:
            result = run(client, port, proc.pid, False, workload=(SIZE, OPEN, warm, COUNT))
            readings.append(dict(warm=warm, lifetime_ns=clock(), **result))
        if proc.poll() is not None:
            raise ValueError("server exit")
    return dict(arm=arm, startup_ns=startup, windows=readings)


def capture(root, client):
    if not __debug__ or digest(client) != CLIENT:
        raise ValueError("enable assertions and use the pinned driver")
    if any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                 "dotnet_jit", "complus_jit")) for k in os.environ):
        raise ValueError("unset JIT and socket overrides")
    GROUPS["HTTP watch"] = "watch"
    builds = pins(root)
    for index, arm in enumerate(ORDER):
        row = trial(root, arm, client)
        if pins(root) != builds or digest(client) != CLIENT:
            raise ValueError("binary changed")
        print(json.dumps(dict(index=index, ids=builds, client=CLIENT, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
