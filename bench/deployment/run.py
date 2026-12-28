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
PROFILES = {"aot": ("aot",), "compare": ("aot", "shared"), "full": tuple(BUILDS)}


def plan(profile="full"):
    # Match the original eight starts per build. For a pair, alternate
    # the leader so each build runs first four times.
    names = PROFILES[profile]
    if profile != "full":
        for i in range(len(BUILDS)):
            for name in (names if i % 2 == 0 else reversed(names)):
                yield i + 1, name
        return

    # Balanced Latin square for eight positions. Each ordered pair of
    # different builds is adjacent exactly once within a round.
    for i in range(len(names)):
        for offset in (0, 1, -1, 2, -2, 3, -3, 4):
            yield i + 1, names[(i + offset) % len(names)]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def files(names=BUILDS):
    paths = {"active", *(BUILDS[name][1] for name in names)}
    for kind in ("jit", "self", "trim"):
        if kind + "/Store" not in paths:
            continue
        paths.update(kind + "/" + file for file in
                     ("Store.dll", "Http11.dll", "Store.runtimeconfig.json", "Store.deps.json"))
    return sorted(paths)


def fingerprints(folder, names=BUILDS):
    if "rattle" in names and digest(folder / "rattle") != digest(folder / "rattle.verdict"):
        raise ValueError("Rattle store differs from its verdict")
    # A framework-dependent publish also has an executable named Store.
    # Refuse to time that apphost as AOT or ignore its managed dependencies.
    if "aot" in names and any((folder / "native" / file).exists()
                              for file in ("Store.dll", "Store.runtimeconfig.json")):
        raise ValueError("expected an isolated Native AOT publish directory")
    paths = files(names)
    for config in paths:
        if not config.endswith(".runtimeconfig.json"):
            continue
        options = json.loads((folder / config).read_text())["runtimeOptions"]
        if options["configProperties"]["System.GC.Server"] is not True:
            raise ValueError("expected server GC")
    return {path: digest(folder / path) for path in paths}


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--profile", choices=PROFILES, default="aot",
                        help="Native AOT (default), compare with shared JIT, or run all eight builds")
    args = parser.parse_args(argv)
    if not __debug__:
        parser.error("the PUT check requires assertions")
    names = PROFILES[args.profile]
    before = fingerprints(args.builds, names)
    manifest = json.dumps(dict(profile=args.profile, builds=before))
    with args.output.open("x") as stream:
        print(manifest, file=stream, flush=True)
        for number, name in plan(args.profile):
            result = trial(args.builds, name)
            print(number, name, result["status"], flush=True)
            print(json.dumps(dict(round=number, server=name, clients=SIZE, **result),
                             separators=(",", ":")), file=stream, flush=True)
        if before != fingerprints(args.builds, names):
            raise RuntimeError("builds changed during capture")
        print(manifest, file=stream)


if __name__ == "__main__":
    main()
