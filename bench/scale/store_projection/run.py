"""Repeated finite GETs on two versions of the .NET store and one-worker nginx."""
import argparse
import json
import os
from pathlib import Path
import random
import tempfile

from comparison.boundary.run import PORTS
from tests.interop import server
from ..copy_path.run import configuration, digest, run
from ..run import CASES, command, store
from .build import MODES

LOADS = {"short": CASES["3 B"], "wide": CASES["3 B"], "large": CASES["64 KiB"]}
NGINX = "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140"
ENGINES = ("stock", "project", "nginx")


def plan():
    rng = random.Random(294)
    for trial in range(1, 6):
        for kind in rng.sample(list(LOADS), len(LOADS)):
            for repeat in (1, 2):
                for mode in rng.sample(ENGINES, len(ENGINES)):
                    yield trial, kind, repeat, mode


def pins(root, nginx):
    ids = dict(nginx=digest(nginx))
    if ids["nginx"] != NGINX:
        raise ValueError("use the nginx binary from the sendfile comparison")
    for mode in MODES:
        ids[mode] = digest(root/mode/"Store.dll")
        for file in ("Http11.dll", "Store.runtimeconfig.json"):
            value = digest(root/mode/file)
            if ids.setdefault(file, value) != value:
                raise ValueError("library or runtime mismatch")
    props = json.loads((root/"stock/Store.runtimeconfig.json").read_text())["runtimeOptions"]["configProperties"]
    if props.get("System.GC.Server") is not True or "System.Runtime.TieredCompilation" in props:
        raise ValueError("runtime settings")
    for name in ("normal", "wide"):
        ids[name] = digest(root/name/"client")
    return ids


def origin(root, mode, work, nginx):
    if mode == "nginx":
        return configuration(work, "on", nginx)
    port = PORTS["C#"]
    cmd = command("C#", ["dotnet", str(root/mode/"Store.dll"), str(port)], work, 4)
    return cmd, port, None


def capture(root, nginx, number):
    hashes = pins(root, nginx)
    for trial, kind, repeat, mode in plan():
        if trial != number:
            continue
        load = LOADS[kind]
        size, _, warmup, _ = load
        client = root/("wide" if kind == "wide" else "normal")/"client"
        with tempfile.TemporaryDirectory() as tmp:
            cmd, port, config = origin(root, mode, Path(tmp), nginx)
            with server(cmd, port) as proc:
                store(port, (bytes(range(256)) * (1 + size//256))[:size])
                result = run(client, port, proc.pid, False, workload=load)
                if proc.poll() is not None:
                    raise RuntimeError("server stopped")
        if pins(root, nginx) != hashes:
            raise ValueError("build changed")
        print(json.dumps(dict(trial=trial, kind=kind, repeat=repeat, mode=mode, hashes=hashes,
                              config=config, warmup=warmup, **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("round", type=int, choices=range(1, 6))
    args = parser.parse_args()
    if not __debug__ or any(k.lower().startswith(("dotnet_tiered", "complus_tiered", "dotnet_processor_count"))
                            for k in os.environ):
        parser.error("enable assertions and remove tiering and processor count overrides")
    capture(args.root.resolve(), args.nginx.resolve(), args.round)
