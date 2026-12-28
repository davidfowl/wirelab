"""Bracket the 40,000 measured GETs on separate .NET diagnostic launches."""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import select
import subprocess
import tempfile
from time import monotonic_ns

from bench.csharp.jit_quiet.capture import sample
from bench.csharp.jit_quiet.report import ALL, check, load, require
from bench.scale.run import PATH, PORTS, process_clock, server, store

PORT = PORTS["C#"]
STORE = Path("comparison/boundary/csharp/bin/Release/net11.0")
FILES = ("Store.dll", "Http11.dll", "Store.deps.json", "Store.runtimeconfig.json")
WORK = dict(sockets=1000, slots=1024, senders=4, size=3, n=40_000)
SETTINGS = dict(DOTNET_gcServer="1", DOTNET_PROCESSOR_COUNT="4")


def schedule():
    for pair in range(3):
        for warm in ((500_000, 200_000) if pair % 2 else (200_000, 500_000)):
            yield dict(pair=pair, warm=warm, **WORK, **SETTINGS)


def identity(root, hook):
    files = {name: root / STORE / name for name in FILES}
    files.update(client=root / "load", hook=hook)
    return {name: sha256(path.read_bytes()).hexdigest() for name, path in files.items()}


def line(stream, timeout):
    """Only the ready signal and one short result line come from the Go client."""
    if not select.select([stream], [], [], timeout)[0]:
        raise TimeoutError("scale client")
    result = stream.readline(256)
    require(result.endswith(b"\n"), "incomplete client line")
    return result


def measure(client, clock, read):
    os.set_blocking(client.stdout.fileno(), False)
    try:
        require(line(client.stdout, 300) == b"ready\n", "warmup")
        go = read()
        start = clock()
        client.stdin.write(b"go\n")
        client.stdin.flush()
        result = line(client.stdout, 90)
        cpu = clock() - start
        done = read()
        require(client.wait(10) == 0, "client exit")
    finally:
        if client.poll() is None:
            client.kill()
            client.wait()
    n, wall, p50, p99, dials = result.split(b",")
    return dict(go=go, done=done, server_ns=cpu, requests=int(n), wall_ns=int(wall),
                p50_us=float(p50), p99_us=float(p99), dials=int(dials))


def trial(root, hook, job, folder):
    env = dict(os.environ, **SETTINGS, DOTNET_STARTUP_HOOKS=str(hook), WIRELAB_JIT_PIPES=str(folder))
    host = ["dotnet", root / STORE / "Store.dll", str(PORT), str(job["slots"])]
    args = [root / "load", str(PORT), PATH, *(str(job[k]) for k in ("size", "sockets", "senders", "warm", "n"))]
    for name in ("in", "out"):
        os.mkfifo(folder / name)
    with open(folder / "in", "r+b", buffering=0) as writer, \
            open(folder / "out", "r+b", buffering=0) as reader, \
            server(host, PORT, env=env) as proc:
        # The hook writes each reply together. Bound even a partial response.
        os.set_blocking(reader.fileno(), False)
        start = monotonic_ns()

        def read(force=False):
            return sample(writer, reader, start, force)

        store(PORT, bytes(range(job["size"])))
        read()  # Prime the observer before taking any measurements.
        clock = process_clock(proc.pid)
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as client:
            result = measure(client, clock, read)
        control = read(True)
        require(proc.poll() is None, "server exit")
    return dict(job=job, control=control, **result)


def validate(row, job, ids):
    require(row["job"] == job, "schedule")
    require(set(ids) == {*FILES, "client", "hook"} and row["ids"] == ids and
            all(re.fullmatch("[0-9a-f]{64}", value) for value in ids.values()), "binary identity")
    require(row["requests"] == job["n"] and type(row["dials"]) is int and
            0 <= row["dials"] <= row["requests"], "GET count")
    require(all(type(row[k]) is int and row[k] > 0 for k in ("server_ns", "wall_ns")) and
            0 < row["p50_us"] <= row["p99_us"] and math.isfinite(row["p99_us"]), "timing")
    go, done, control = row["go"], row["done"], row["control"]
    check(go)
    check(done, go)
    check(control, done)
    require(done["before"] - go["after"] >= row["wall_ns"], "clock coverage")
    require(all(control[k] > done[k] for k in ("methods", "il", "local")), "positive control")


def capture(root, hook):
    overrides = ("tier", "jit", "startup_hooks", "system_net_sockets")
    if not __debug__ or any(k.lower().startswith(("dotnet_", "complus_")) and
                            k.lower().split("_", 1)[1].startswith(overrides) for k in os.environ):
        raise ValueError("enable assertions and unset tier, JIT, startup hook and socket overrides")
    ids = identity(root, hook)
    for job in schedule():
        with tempfile.TemporaryDirectory() as tmp:
            row = dict(ids=ids, **trial(root, hook, job, Path(tmp)))
        validate(row, job, identity(root, hook))
        print(json.dumps(row, separators=(",", ":")), flush=True)


def replay(rows):
    seen = set()
    for row, job in zip(rows, schedule(), strict=True):
        validate(row, job, rows[0]["ids"])
        key = row["wall_ns"], row["server_ns"], row["go"]["before"]
        require(key not in seen, "duplicate trial")
        seen.add(key)
    print("pair warm methods IL_bytes compile_ms observer_methods CPU_us/GET dials")
    for row in rows:
        methods, il, ticks, local = (row["done"][k] - row["go"][k] for k in ALL)
        print(row["job"]["pair"], row["job"]["warm"], methods, il, ticks / 10_000,
              local, round(row["server_ns"] / row["requests"] / 1000, 3), row["dials"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", nargs="?", type=Path)
    cli.add_argument("hook", nargs="?", type=Path)
    cli.add_argument("--replay", type=Path)
    args = cli.parse_args()
    if args.replay and not (args.root or args.hook):
        replay(load(args.replay))
    elif args.root and args.hook and not args.replay:
        capture(args.root.resolve(), args.hook.resolve())
    else:
        cli.error("supply a snapshot and hook DLL, or --replay FILE")
