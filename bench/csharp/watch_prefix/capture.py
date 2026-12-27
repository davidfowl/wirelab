"""Separate held handlers, stock-policy updates, and counter-free timing."""
import json
import os
from pathlib import Path
from subprocess import PIPE
import sys

from bench.csharp import dispatch
from bench.csharp.early_tier.run import CLIENT, COUNT, GROUPS, HOST, OPEN, PORT, SIZE, WINDOWS, trial
from bench.scale.copy_path.run import line, run, store
from bench.scale.run import SPARE
from conformance.run import child
from tests.interop import port_lock
from .build import ARMS, digest

ORDER = (*ARMS, *reversed(ARMS))


def emit(**data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def pins(root, client):
    if not __debug__ or digest(client) != CLIENT:
        raise ValueError("enable assertions and use the pinned client")
    ids = {}
    for arm in ARMS:
        folder = root / arm
        ids[arm] = digest(folder / "Http11.dll")
        if ids[arm] != digest(folder / "check/Http11.dll"):
            raise ValueError("different dispatch library")
        for name in HOST:
            h = digest(folder / name)
            if ids.setdefault(name, h) != h:
                raise ValueError("different host")
        cfg = json.loads((folder / "Store.runtimeconfig.json").read_text())
        if cfg["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
            raise ValueError("server GC")
    if ids["stock"] == ids["prefix"]:
        raise ValueError("unchanged library")
    return ids


def control(root, client, ids):
    for arm in ARMS:
        for runtime in ("default", "single"):
            result = dispatch.measure(root / arm / "check/Store.dll", runtime, "handler", "sync", 8, 2000)
            emit(arm=arm, library=ids[arm], dispatch=result)
            if result["complete"] != 8 or result["pending"] or result["observed_ms"] < 2000:
                raise ValueError("blocked callback")
    folder = root / "observer"
    cmd = ["dotnet", str(folder / "Store.dll"), str(PORT), str(OPEN + SPARE)]
    with port_lock(PORT), child(cmd, PORT, stdin=PIPE, stdout=PIPE, text=True) as server, server.stdin:
        if line(server) != "ready":
            raise ValueError("observer startup")
        store(PORT, bytes(range(256)) * (SIZE // 256))
        data = run(client, PORT, server.pid, False, workload=(SIZE, OPEN, WINDOWS[0], COUNT))
        server.stdin.write("sample\n")
        server.stdin.flush()
        emit(samples=json.loads(line(server)), library=digest(folder / "Http11.dll"),
             host=digest(folder / "Store.dll"), driver=CLIENT, window=data)


def capture(root, client, mode):
    if any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                 "dotnet_jit", "complus_jit")) for k in os.environ):
        raise ValueError("unexpected socket or JIT override")
    GROUPS["HTTP watch"] = "watch"
    ids = pins(root, client)
    if mode == "control":
        control(root, client, ids)
    elif mode == "time":
        for index, arm in enumerate(ORDER):
            emit(index=index, ids=ids, client=CLIENT, **trial(root, arm, client))
            if ids != pins(root, client):
                raise ValueError("build changed")
    else:
        raise ValueError("expected control or time")
    if ids != pins(root, client):
        raise ValueError("build changed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])
