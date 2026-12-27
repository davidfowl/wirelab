"""Two short opposing pairs on original hosts, without instrumentation."""
import argparse
import json
import os
from pathlib import Path

from bench.scale.copy_path.run import run, server, store
from .control import pins
from .run import PORT, CLIENT, SENDERS, SPARE, WARM, COUNT, digest

ORDER = ("stock", "two", "two", "stock")


def identity(root):
    stock, two = [pins(root / arm) for arm in ("stock", "two")]
    library = two.pop("Http11.dll")
    baseline = stock.pop("Http11.dll")
    deps = {digest(root / arm / "Store.deps.json") for arm in ("stock", "two")}
    if stock != two or baseline == library or len(deps) != 1:
        raise ValueError("different hosts or identical libraries")
    return dict(stock=baseline, two=library, **stock)


def capture(root, client):
    if not __debug__ or digest(client) != CLIENT:
        raise ValueError("enable assertions and use the pinned client")
    if any(k.lower().startswith(("dotnet_tiered", "complus_tiered", "dotnet_system_net_sockets")) for k in os.environ):
        raise ValueError("use default tiering and socket options")
    ids = identity(root)
    for index, arm in enumerate(ORDER):
        cmd = ["dotnet", str(root / arm / "Store.dll"), str(PORT), str(SENDERS + SPARE)]
        with server(cmd, PORT) as proc:
            store(PORT, bytes(range(256)) * 256)
            row = run(client, PORT, proc.pid, False, workload=(65536, SENDERS, WARM, COUNT))
            if proc.poll() is not None:
                raise ValueError("server exited")
        if ids != identity(root) or digest(client) != CLIENT:
            raise ValueError("build changed")
        print(json.dumps(dict(index=index, arm=arm, ids=ids, driver=CLIENT, bytes=65536, warm=WARM, **row),
                         separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("client", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.client.resolve())
