"""Matched public C# stores and single-process nginx with four Go senders."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from bench.csharp.stack_pair.run import CLIENT
from bench.scale.copy_path import run as scale
from bench.scale.run import CASES, command
from .build import digest

SHAPES = ("3 B", "64 KiB", "100 open", "1000 open")
ORDER = ("stock", "scalar", "nginx") * 2


def plan():
    for trial in (1, 2):
        for shape in (SHAPES if trial == 1 else SHAPES[::-1]):
            for arm in (ORDER if trial == 1 else ORDER[::-1]):
                yield trial, shape, arm


def pins(root, client, nginx):
    ids = dict(client=digest(client), nginx=digest(nginx))
    for arm in ("stock", "scalar"):
        ids[arm] = digest(root / arm / "Http11.dll")
        for name in ("Store.dll", "Store.runtimeconfig.json", "Store.deps.json"):
            value = digest(root / arm / name)
            if ids.setdefault(name, value) != value:
                raise ValueError("store changed")
    if ids["client"] != CLIENT:
        raise ValueError("use bench.scale.copy_path.build for the client handshake")
    if ids["stock"] == ids["scalar"]:
        raise ValueError("same library")
    return ids


def capture(root, client, nginx):
    if not __debug__ or any(k in os.environ for k in ("DOTNET_TieredCompilation", "COMPlus_TieredCompilation")):
        raise ValueError("enable assertions and use default tiering")
    ids = pins(root, client, nginx)
    for trial, shape, arm in plan():
        size, connections, warm, _ = CASES[shape]
        print(trial, shape, arm, file=sys.stderr, flush=True)
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            if arm == "nginx":
                cmd, port, config = scale.configuration(work, "on", nginx)
            else:
                port, config = scale.PORTS["C#"], None
                cmd = command("C#", ["dotnet", root / arm / "Store.dll", str(port)], work, connections)
            with scale.server(cmd, port) as proc:
                scale.store(port, (bytes(range(256)) * (1 + size // 256))[:size])
                result = scale.run(client, port, proc.pid, False, workload=CASES[shape])
                if proc.poll() is not None:
                    raise RuntimeError("premature server exit")
        if pins(root, client, nginx) != ids:
            raise ValueError("binary changed")
        print(json.dumps(dict(trial=trial, shape=shape, arm=arm, hashes=ids, config=config, warm=warm,
                              **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    capture(*[Path(x).resolve() for x in sys.argv[1:]])
