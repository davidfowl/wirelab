"""Check whether sharing a deep batch buys more completed GETs per second."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from statistics import median
from tempfile import TemporaryDirectory

from bench.scale.active import report, run
from comparison.boundary.run import nginx_command
from .gates import require

PINS = {
    "shipping": "9052eb1b6a40595028f4c37f6cfdcfe5ae8f8f2bbc685bd4b069a7f53e3f5dcc",
    "stable": "c402ad7ef7b3dcffba3557cbfd49ac9f03925a839ec6732842c388744e1e5c91",
    "share": "6857c952febe8407d401157abb3c4cec27594039c4debc9ccb7b40aa60563ef4",
    "nginx x4": "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140",
    "Hyper": "a7db59a6cfd6e5c05b07472924de0e5cb3feac00436e40f83b7bf8e86b1e3094",
    "active": "f2536e6854922f6abdedc710c3fa130cdd69bd2172ac08479f350baa2e328ade",
}
ORDER = ("stable", "nginx x4", "shipping", "share", "Hyper", "repeat")


def plan():
    for i in range(6):
        # Rotate through every position. Alternate the order of client counts.
        order = ORDER[i:] + ORDER[:i]
        for size in ((1000, 100) if i % 2 else (100, 1000)):
            for arm in order:
                yield i+1, size, arm


def capture(path, folder, nginx, hyper):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "use CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    bins = {"nginx x4": nginx, "Hyper": hyper, "active": folder/"active"}
    for name in PINS.keys() - bins.keys():
        bins[name] = folder/"stores"/name

    def verify():
        for name, program in bins.items():
            require(sha256(program.read_bytes()).hexdigest() == PINS[name], name)

    verify()
    with path.open("x") as stream:
        for number, size, arm in plan():
            name = "stable" if arm == "repeat" else arm
            engine = name if name in ("Hyper", "nginx x4") else "Blood"
            with TemporaryDirectory() as tmp:
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                cmd = (nginx_command(nginx, Path(tmp), port) if engine == "nginx x4"
                       else [str(bins[name]), str(port)])
                with run.server(run.command(engine, cmd, Path(tmp), size), port) as proc:
                    result = run.measure(proc, bins["active"], port, size, engine)
                row = dict(server=engine, clients=size, round=number, **run.listener(engine, size), **result)
                print(json.dumps(dict(arm=arm, sha256=PINS[name], driver=PINS["active"], row=row)),
                      file=stream, flush=True)
    verify()


def metrics(r):
    cpu = r["cpu_ns"]
    wall = r["wall_ns"]
    return (r["checked"] * 1e9 / wall, cpu / r["checked"] / 1000, cpu / wall,
            r["dispatch_us"][1]/1000, r["exchange_us"][1]/1000, r["release_us"][1]/1000,
            max(r["warm_kib"], r["end_kib"], *r["samples_kib"]), r["end_kib"])


def read(lines):
    groups = {(size, arm): [] for size in (100, 1000) for arm in ORDER}
    for line, (number, size, arm) in zip(lines, plan(), strict=True):
        data = json.loads(line)
        r = data["row"]
        name = "stable" if arm == "repeat" else arm
        engine = name if name in ("Hyper", "nginx x4") else "Blood"
        require(data["arm"] == arm and data["sha256"] == PINS[name] and data["driver"] == PINS["active"],
                "different build or order")
        require((r["round"], r["clients"], r["server"]) == (number, size, engine)
                and r.get("pool") == run.listener(engine, size).get("pool"), "listener")
        report.check(r)
        require(r["status"] == "ok", "incomplete capture")
        groups[size, arm].append(metrics(r))
    return groups


def decision(groups):
    med = {key: list(map(median, zip(*rows))) for key, rows in groups.items()}
    for key, values in med.items():
        print(*key, *(round(x, 3) for x in values))
    candidate = med[1000, "share"]
    for arm in ("stable", "repeat"):
        base = med[1000, arm]
        if candidate[0] <= base[0] or candidate[1] > base[1] or candidate[4] > base[4]:
            return 1
    return 0


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=3, metavar=("OUT", "NGINX", "HYPER"))
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *(p.resolve() for p in args.capture))
    with args.path.open() as stream:
        groups = read(stream)
    raise SystemExit(decision(groups))
