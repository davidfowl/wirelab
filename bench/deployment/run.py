"""Compare application deployments with the existing checked store client."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import socket
import tempfile
import time

from bench.scale.active.run import measure, processes, resident
from bench.scale.run import command
from comparison.boundary.run import nginx_command
from tests.interop import server

SIZE = 1000
# Use deployment names, separate from the historical active matrix where
# "Blood" above 166 connections denotes an unsupported configuration.
BUILDS = {
    "shared": ("C#", "jit/Store"),
    "self": ("C#", "self/Store"),
    "trim": ("C#", "trim/Store"),
    "aot": ("C#", "native/Store"),
    "repeat": ("C#", "jit/Store"),
    "blood": ("Blood", "blood"),
    "rattle": ("Rattle", "rattle"),
    "nginx": ("nginx x4", "nginx"),
}


def plan():
    # Balanced Latin square for eight positions. Each ordered pair of
    # different builds is adjacent exactly once within a round.
    names = list(BUILDS)
    for i in range(len(names)):
        for offset in (0, 1, -1, 2, -2, 3, -3, 4):
            yield i + 1, names[(i + offset) % len(names)]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def files():
    paths = {"active", *(path for _, path in BUILDS.values())}
    for kind in ("jit", "self", "trim"):
        paths.update(kind + "/" + file for file in
                     ("Store.dll", "Http11.dll", "Store.runtimeconfig.json", "Store.deps.json"))
    return sorted(paths)


def fingerprints(folder):
    if digest(folder / "rattle") != digest(folder / "rattle.verdict"):
        raise ValueError("Rattle store differs from its verdict")
    for kind in ("jit", "self", "trim"):
        config = kind + "/Store.runtimeconfig.json"
        options = json.loads((folder / config).read_text())["runtimeOptions"]
        if options["configProperties"]["System.GC.Server"] is not True:
            raise ValueError("expected server GC")
    return {path: digest(folder / path) for path in files()}


def snapshot(proc, pids):
    if proc.poll() is not None or sorted(processes(proc.pid)) != pids:
        raise RuntimeError("server or worker changed")
    return resident(pids)


@contextmanager
def launch(folder, name):
    engine, binary = BUILDS[name]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        path = folder / binary
        base = nginx_command(path, work, port) if name == "nginx" else [path, str(port)]
        cmd = command(engine, base, work, SIZE)
        with server(cmd, port) as proc:
            pids = sorted(processes(proc.pid))
            if len(pids) != (5 if name == "nginx" else 1):
                raise RuntimeError("unexpected server process count")
            yield proc, port, pids


def trial(folder, name):
    engine, _ = BUILDS[name]
    with launch(folder, name) as (proc, port, pids):
        # The startup connect probe has closed. No HTTP request yet.
        time.sleep(1)
        ready = snapshot(proc, pids)
        row = measure(proc, folder / "active", port, SIZE, engine)
        if row["status"] == "ok":
            # measure() has joined the client. Its end_kib sample was
            # taken earlier, with the sockets still open.
            start = time.monotonic_ns()
            time.sleep(1)
            row.update(ready_kib=ready, delay_ns=time.monotonic_ns() - start,
                       after_kib=snapshot(proc, pids))
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("the PUT check requires assertions")
    before = fingerprints(args.builds)
    with args.output.open("x") as stream:
        print(json.dumps(before), file=stream, flush=True)
        for number, name in plan():
            result = trial(args.builds, name)
            print(number, name, result["status"], flush=True)
            print(json.dumps(dict(round=number, server=name, clients=SIZE, **result),
                             separators=(",", ":")), file=stream, flush=True)
        if before != fingerprints(args.builds):
            raise RuntimeError("builds changed during capture")
        print(json.dumps(before), file=stream)
