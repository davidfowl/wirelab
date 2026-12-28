"""Eight rotating positions for one concentrated room, spread work and two references."""
import argparse
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess

from bench.scale.active import report, run
from bench.scale.rattle_claim_expiry.pins import PINS, verify
from bench.scale.rattle_watches.trial import require
from . import load, rooms

ORDER = ("stock", "single4", "spread8", "single2", "Hyper", "spread4", "single8", "spread2")


def config(arm):
    if arm in ("stock", "Hyper"):
        return arm, 1 if arm == "stock" else 0, "single"
    return "guard", int(arm[-1]), arm[:-1]


def schedule(reverse=False, pilot=False):
    if pilot:
        require(not reverse, "no reverse pilot")
        yield from [(1, arm) for arm in ("single8", "spread4", "stock", "Hyper")]
        return
    trials = [(i+1, name) for i in range(len(ORDER)) for name in ORDER[i:]+ORDER[:i]]
    yield from reversed(trials) if reverse else trials


def launch(bins, driver, arm):
    name, count, shape = config(arm)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    cmd = [str(bins[name]), str(port)]
    if count:
        require(run.command("Rattle", cmd, None, load.OPEN) == [*cmd, "8", "1024"], "pool")
        cmd += ["8", "1024"]
        if name != "stock":
            cmd.append(str(count))
    with run.server(cmd, port) as proc:
        return load.measure(proc, driver, port, count, shape, partial(rooms.observe, width=count))


def capture(path, folder, driver, hyper, reverse=False, pilot=False):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1, 2, 3}, "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    require("WIRELAB_CLAIM_MS" not in os.environ, "trace must be off")
    require(not pilot, "pilot captured with f5dc3ebb driver")
    bins = dict(stock=folder/"stock", guard=folder/"guard", Hyper=hyper)
    verify(bins)
    require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER, "driver")
    with path.open("x") as stream:
        for n, arm in schedule(reverse, pilot):
            name, count, _ = config(arm)
            row = dict(round=n, arm=arm, server_sha=PINS[name], driver=load.DRIVER,
                       workers=[8//count]*count if count else [], slots=[1024//count]*count if count else [])
            try:
                row.update(launch(bins, driver, arm))
            except (ValueError, AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, arm, row.get("failure", "ok"), flush=True)
    verify(bins)
    require(sha256(driver.read_bytes()).hexdigest() == load.DRIVER, "changed driver")


def read(lines, reverse=False, pilot=False):
    groups = {}
    for line, (n, arm) in zip(lines, schedule(reverse, pilot), strict=True):
        data = json.loads(line)
        name, width, shape = config(arm)
        require((data["round"], data["arm"], data["server_sha"], data["driver"]) ==
                (n, arm, PINS[name], load.PILOT if pilot else load.DRIVER), "launch")
        require(data["workers"] == ([8//width]*width if width else []) and
                data["slots"] == ([1024//width]*width if width else []), "fixed limits")
        require("failure" not in data, data.get("failure", "trial"))
        require(data["reused"] == load.OPEN, "missing reuse")
        require(data["selected"] == load.select_indices(data["owners"], width, shape), "assignment")
        require(data["end_map"] == sha256(data["owners"].encode()).hexdigest(), "ownership changed")
        row = dict(round=n, clients=load.HOT, server="Hyper" if not width else "Rattle", **data["result"])
        require(row["status"] == "ok", "unverified")
        report.check(row)
        groups.setdefault(arm, []).append(row)
    return groups


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--pilot", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--capture", nargs=3, type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *(p.resolve() for p in args.capture), args.reverse, args.pilot)
    with args.path.open() as stream:
        groups = read(stream, args.reverse, args.pilot)
    print(sum(r["checked"] for cases in groups.values() for r in cases), "checked")
