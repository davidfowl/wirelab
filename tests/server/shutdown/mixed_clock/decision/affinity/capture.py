"""Observe the report pipe during fixed .NET stops on two Linux CPUs."""
import argparse
import array
from contextlib import ExitStack
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import termios
from time import monotonic_ns
from unittest.mock import patch

from ....mixed import sample
from ... import build_load
from ...capture import shutdown
from ..capture import observe
from ..native import theorem

# Index of the client CPU. The server gets the other one.
PLAN = {"before": (0, 1), "during": (0, 1, 1, 0), "after": (1, 0)}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def snapshot(stream):
    count = array.array("i", [0])
    before = sample()
    fcntl.ioctl(stream, termios.FIONREAD, count, True)
    return dict(before=before, pending=count[0], checked=monotonic_ns())


def stop(app, client, server, jobs):
    child, pause, control = shutdown.child, shutdown.pause, shutdown.control_line
    masks, reports = {}, {}

    def pinned(command, port, **kwargs):
        return child(["taskset", "-c", str(server), *command], port, **kwargs)

    def barrier(proc, sock, reader, phase, index):
        pause(proc, sock, reader, phase, index)
        if index == 3:
            masks.update(client=sorted(os.sched_getaffinity(0)),
                         server=sorted(os.sched_getaffinity(proc.pid)))
            for name, job in jobs.items():
                # A compiler may finish between launch and this barrier.
                # Do not sample a reaped PID or drop the portable outcome.
                masks[name] = None if job.poll() is not None else sorted(os.sched_getaffinity(job.pid))

    def receive(proc, expected, **kwargs):
        if expected not in ("written 2", "written 3"):
            return control(proc, expected, **kwargs)
        report = reports[expected[-1]] = snapshot(proc.stdout)
        line = control(proc, expected, **kwargs)
        report.update(after=sample(), line=line.decode("ascii"))
        return line

    os.sched_setaffinity(0, {client})
    with (patch.object(shutdown, "child", pinned), patch.object(shutdown, "pause", barrier),
          patch.object(shutdown, "control_line", receive), patch.object(build_load, "trial", observe)):
        row = build_load.measure(app, True, jobs, detail=True)
    return dict(masks=masks, reports=reports, **row)


def emit(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def run(app, tree, graph, *, until_exit=False):
    original = os.sched_getaffinity(0)
    cpus = sorted(original)[:2]
    command, env = theorem(tree, graph)
    library = app.with_name("Http11.dll")
    binaries = dict(checks=digest(app), library=digest(library))
    outputs = {"blood": tree / "tests/library/blood/checks",
               "rattle": tree / "src/rattle/bazel-out/k8-fastbuild/bin/http11.theorem"}
    if any(path.exists() for path in outputs.values()):
        raise ValueError("prepare a fresh build tree")

    def block(phase, jobs):
        passed = True
        for client in PLAN[phase]:
            if until_exit and any(job.poll() is not None for job in jobs.values()):
                break
            row = stop(app, cpus[client], cpus[1-client], jobs)
            emit(dict(phase=phase, cpus=cpus, binaries=binaries, **row))
            passed &= "error" not in row["verdict"]
            if until_exit and None in row["after"].values():
                # The tail is retained but cannot qualify as a loaded stop.
                passed = False
                break
            for key in row["client"]:
                stamps = row["portable"][key]
                for name in jobs:
                    lo, hi = stamps["before"][name], stamps["after"][name]
                    passed &= lo is not None and hi is not None and lo < hi
        return passed

    try:
        passed = block("before", {})
        os.sched_setaffinity(0, {cpus[0]})
        with ExitStack() as stack:
            def launch(cmd, folder, env=None):
                return stack.enter_context(subprocess.Popen(cmd, cwd=tree / folder, env=env,
                                                            stdout=sys.stderr))
            jobs = {"rattle": launch(command, "src/rattle", os.environ | env),
                    "blood": launch(["blood", "build", "-o", "checks"], "tests/library/blood")}
            passed &= block("during", jobs)
            exits = {name: proc.wait(timeout=1200) for name, proc in jobs.items()}
        passed &= block("after", {})
        emit(dict(exits=exits, ticks=os.sysconf("SC_CLK_TCK"),
                  outputs={k: digest(v) for k, v in outputs.items() if v.exists()},
                  binaries=dict(checks=digest(app), library=digest(library))))
        return passed and not any(exits.values()) and all(p.exists() for p in outputs.values())
    finally:
        os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("tree", type=Path)
    parser.add_argument("graph", type=Path)
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and at least two CPUs")
    raise SystemExit(int(not run(args.app.resolve(), args.tree.resolve(), json.loads(args.graph.read_text()))))
