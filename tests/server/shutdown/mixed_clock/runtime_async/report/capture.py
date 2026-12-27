"""Join portable body samples and final .NET writer observations on the same stop."""
import argparse
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from ..capture import PLAN, Reader, affinity, shutdown
from ...decision.capture import build, instrument_copy, observe

MODES = ("check", "report")


def prepare(root):
    # Keep the same GC policy as the ordinary host.
    root.mkdir()
    shutil.copy("Directory.Build.props", root)
    return build(root, instrument_copy=instrument_copy)


def identity(app):
    config = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if config["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC required")
    return dict(checks=affinity.digest(app), library=affinity.digest(app.with_name("Http11.dll")))


def stop(app, client, server, jobs, traced, hold="none"):
    pipe = None
    points = {}
    pause, prefix = shutdown.pause, shutdown.body_prefix

    def barrier(proc, *args):
        nonlocal pipe
        pause(proc, *args)
        pipe = proc.stdout

    def body(reader, expire, fill=b"w"):
        if fill in (b"2", b"3"):
            reader = Reader(reader, pipe, points.setdefault(fill.decode(), []))
        return prefix(reader, expire, fill)

    def run(host, _mode):
        if traced:
            return observe(host, hold)
        return dict(verdict=shutdown.schedule(["dotnet", str(host), "--shutdown"],
                                              "mixed", True, resume=[2, 3]))

    with (patch.object(affinity, "observe", run), patch.object(shutdown, "pause", barrier),
          patch.object(shutdown, "body_prefix", body)):
        row = original_stop(app, client, server, jobs)
    return dict(sampled=True, points=points, traced=traced, **row)


original_stop = affinity.stop


def capture(plain, traced, tree, graph, modes, isolated):
    apps = {False: plain, True: traced}
    pins = {key: identity(app) for key, app in apps.items()}
    if pins[False] == pins[True]:
        raise ValueError("expected distinct hosts")
    if isolated:
        cpus = sorted(os.sched_getaffinity(0))[:2]
        passed = True
        for number in isolated:
            _, client, instrumented = PLAN[number - 1]
            row = stop(apps[instrumented], cpus[client], cpus[1-client], {}, instrumented)
            affinity.emit(dict(trial=number, cpus=cpus, binaries=pins[instrumented], **row))
            passed &= "error" not in row["verdict"]
        return passed and all(identity(app) == pins[key] for key, app in apps.items())
    if modes:
        cpus = sorted(os.sched_getaffinity(0))[:2]
        for hold in modes:
            row = stop(traced, *cpus, {}, True, hold)
            affinity.emit(dict(cpus=cpus, binaries=pins[True], **row))
        return all(identity(app) == pins[key] for key, app in apps.items())

    order = iter(PLAN)

    def pair(_app, client, server, jobs):
        _, _, instrumented = next(order)
        row = stop(apps[instrumented], client, server, jobs, instrumented)
        return dict(host=pins[instrumented], **row)

    cpus = {p: tuple(c for phase, c, _ in PLAN if phase == p) for p in affinity.PLAN}
    with patch.object(affinity, "PLAN", cpus), patch.object(affinity, "stop", pair):
        passed = affinity.run(plain, tree, graph)
    current = [identity(plain), identity(traced)]
    affinity.emit(dict(hosts=current))
    return current == [pins[False], pins[True]] and passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plain", type=Path)
    parser.add_argument("traced", type=Path)
    parser.add_argument("tree", type=Path, nargs="?")
    parser.add_argument("graph", type=Path, nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--controls", action="store_true")
    group.add_argument("--isolated", type=int, nargs="+", choices=range(1, len(PLAN) + 1))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and two CPUs")
    if args.controls or args.isolated:
        if args.tree or args.graph or (args.isolated and args.reverse):
            parser.error("omit compilers and use --reverse only with --controls")
    elif args.reverse or not (args.tree and args.graph):
        parser.error("use a fresh tree and graph for the paired schedule")
    original = os.sched_getaffinity(0)
    try:
        passed = capture(args.plain.resolve(), args.traced.resolve(),
                         args.tree.resolve() if args.tree else None,
                         json.loads(args.graph.read_text()) if args.graph else None,
                         (MODES[::-1] if args.reverse else MODES) if args.controls else (), args.isolated)
    finally:
        os.sched_setaffinity(0, original)
    raise SystemExit(int(not passed))
