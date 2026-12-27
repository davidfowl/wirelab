"""Compare two stock launches with the lazy reader over successive client cohorts."""
import argparse
import json
from pathlib import Path
import socket
import time
from unittest.mock import patch

from tests.library.consumers import request
from bench.scale.run import PATH
from bench.scale.active import run as active
from ...run import SIZE, fingerprints, launch, snapshot
from ..check import suffix
from ..idle import quiet
from comparison.boundary import run as boundary

NAMES = ("stock", "lazy", "repeat")
COHORTS = 3
# The server allows 100 requests. Leave room for warmup and a reusable final reply.
WAVES = 96


def orders():
    for i in range(len(NAMES)):
        yield NAMES[i:] + NAMES[:i]


def schedule():
    for number, order in enumerate(orders(), 1):
        for name in order:
            for cohort in range(1, COHORTS + 1):
                yield number, name, cohort


def watcher(pid):
    for file in Path(f"/proc/{pid}/task").glob("*/comm"):
        try:
            if file.read_text().startswith("HTTP watch"):
                return True
        except FileNotFoundError:
            pass
    return False


def checks(root):
    with launch(root, "shared") as (_, port, _):
        suffix(port)
        boundary.check_pipeline("C#", port)
        boundary.check_replacement("C#", port)
        boundary.check_lengths("C#", port)
        for history in boundary.histories():
            boundary.check_history(port, history)


def replace(port, payload):
    # Only the first cohort creates the key. Later PUTs replace its value.
    with socket.create_connection(("127.0.0.1", port), boundary.TIMEOUT) as peer, peer.makefile("rb") as reader:
        head = f"Content-Length: {len(payload)}\r\nConnection: close\r\n".encode()
        peer.sendall(request(b"PUT", PATH.encode(), head) + payload)
        boundary.receive(reader, 204, b"")
        if reader.read(1):
            raise RuntimeError("unexpected replacement bytes")


def run(stock, lazy, path, idle=False):
    roots = dict(stock=stock, repeat=stock, lazy=lazy)
    ids = {k: fingerprints(root) for k, root in roots.items()}
    if ids["stock"]["active"] != ids["lazy"]["active"] or ids["stock"]["jit/Http11.dll"] == ids["lazy"]["jit/Http11.dll"]:
        raise ValueError("expected two reader builds and one client")
    if not idle:
        for root in (stock, lazy):
            checks(root)
    with path.open("x") as output, patch.object(active, "WAVES", WAVES):
        for number, order in enumerate(orders(), 1):
            for name in order:
                root = roots[name]
                print(number, name, flush=True)
                if idle:
                    row = quiet(root, "shared")
                    row.update(round=number, server=name, library=ids[name]["jit/Http11.dll"])
                    print(json.dumps(row, separators=(",", ":")), file=output, flush=True)
                    continue
                with launch(root, "shared") as (proc, port, pids):
                    for cohort in range(1, COHORTS + 1):
                        with patch.object(active, "store", active.store if cohort == 1 else replace):
                            row = active.measure(proc, root / "active", port, SIZE, "C#")
                        if row["status"] != "ok" or not watcher(proc.pid):
                            raise RuntimeError(f"{name} {cohort} {row['status']}, expected Linux watcher")
                        time.sleep(1)
                        row.update(round=number, server=name, cohort=cohort, clients=SIZE,
                                   library=ids[name]["jit/Http11.dll"], client=ids[name]["active"],
                                   app=ids[name]["jit/Store.dll"], closed_kib=snapshot(proc, pids))
                        print(json.dumps(row, separators=(",", ":")), file=output, flush=True)
    if ids != {k: fingerprints(root) for k, root in roots.items()}:
        raise RuntimeError("build changed during trial")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("stock", "lazy", "path"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--idle", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    run(args.stock.resolve(), args.lazy.resolve(), args.path, args.idle)
