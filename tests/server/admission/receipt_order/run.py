"""Match #165 receive stamps with #157 worker events in the same private run."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time

from tests.interop import server
from tests.library import busy_progress as progress
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from tests.server.admission.receive_stamps.run import measure
from . import control


def schedule():
    for block in range(1, 5):
        order = ("observed", "pipelined")
        for case in (order if block % 2 else reversed(order)):
            yield f"{block}-{case}-stamp", case


def busy(folder, app, hook, cpu, split):
    folder.mkdir()
    trace = dict(mode="busy", split=split, policy="cancel-read")
    port, slots = progress.PORT, progress.SLOTS
    cmd = ["taskset", "-c", str(cpu), "dotnet", app, str(port), str(slots)]
    env = monitor.environment(hook, folder)
    env["HTTP11_BUSY_CASE"] = "busy"
    try:
        with (folder / "server.log").open("x") as log, server(cmd, port, env=env, stderr=log) as proc:
            trace["server_cpus"] = sorted(os.sched_getaffinity(proc.pid))
            trace["client_cpus"] = sorted(os.sched_getaffinity(0))
            with monitor.measure(proc.pid, folder) as counters:
                trace.update(metrics=counters, start_ns=time.monotonic_ns())
                try:
                    measure("stamp")(port, slots, trace=trace, split=split)
                finally:
                    trace["end_ns"] = time.monotonic_ns()
    except (AssertionError, OSError) as error:
        if "first" not in trace and "error" not in trace.get("waiter", {}):
            raise
        trace["exception"] = repr(error)
    finally:
        (folder / "clients.json").write_text(json.dumps(trace) + "\n")
    (folder / "client.cpu").write_text(str(trace["client_cpu_ns"]))


def capture(root, client, other):
    if time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("expected Linux monotonic clock")
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("choose two different available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        app = busy_probe.build(Path(tmp))
        hook = monitor.build(Path(tmp))
        hashes = {p.name: digest(p) for p in (app, app.with_name("Http11.dll"), hook)}
        settings = dict(client=client, other=other, builds=hashes)
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        for held in (False, True):
            control.capture(app, root / ("held" if held else "verified"), held)
        try:
            os.sched_setaffinity(0, {client})
            for name, case in schedule():
                print("Capturing", name, flush=True)
                busy(root / name, app, hook, other, progress.CASES[case][0])
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", nargs=2, type=int)
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and supply --cpus CLIENT SERVER only for capture")
    if args.keep:
        capture(args.keep, *args.cpus)
    from .report import replay
    replay(args.keep or args.replay)
