"""Separate the .NET host stop line from its portable observation (#235)."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep
from unittest.mock import patch

from .. import capture as runtime
from ..capture import affinity, build, decisions, instrument

STOP = "stopped TimedOut 0"
CONTROLS = ("none", "host", "reader")
HOST = ("listener", "joined", "dumped", "writing", "printed")


def instrument_copy(library, app):
    runtime.instrument_copy(library, app)
    line = 'Console.WriteLine($"stopped {result} {Volatile.Read(ref successors)}");'
    instrument(app / "ShutdownProbe.cs", [
        ("var result = await listener;", """var result = await listener;
        long listenerDone = System.Diagnostics.Stopwatch.GetTimestamp();"""),
        ("WorkerClock.Dump();", """long joined = System.Diagnostics.Stopwatch.GetTimestamp();
        WorkerClock.Dump();"""),
        (line, """long dumped = System.Diagnostics.Stopwatch.GetTimestamp();
        if (Environment.GetEnvironmentVariable("STOP_DELAY") == "host") Thread.Sleep(1200);
        long writing = System.Diagnostics.Stopwatch.GetTimestamp();
        """ + line + """
        long printed = System.Diagnostics.Stopwatch.GetTimestamp();
        File.WriteAllText(Environment.GetEnvironmentVariable("STOP_TRACE")!,
            $"stop listener={listenerDone} joined={joined} dumped={dumped} writing={writing} printed={printed}");"""),
    ])


def observe(app, mode, *, delay="none"):
    control = decisions.shutdown.control_line
    report = {}

    def receive(proc, expected, **kwargs):
        if expected != STOP:
            return control(proc, expected, **kwargs)
        report.update(affinity.snapshot(proc.stdout))
        line = control(proc, expected, **kwargs)
        report["received"] = monotonic_ns()
        if delay == "reader":
            sleep(1.2)
        report["after"] = affinity.sample()
        report["returned"] = monotonic_ns()
        return line

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "stop"
        with (patch.dict(os.environ, STOP_TRACE=str(path), STOP_DELAY=delay),
              patch.object(decisions.shutdown, "control_line", receive)):
            row = runtime.observe(app, mode)
        # Keep incomplete evidence visible if the host was killed mid-dump.
        report["host"] = path.read_text() if path.exists() else ""
        return dict(stop_delay=delay, stop_report=report, **row)


def controls(app):
    original = os.sched_getaffinity(0)
    cpus = sorted(original)[:2]
    try:
        for delay in CONTROLS:
            with patch.object(affinity, "observe", partial(observe, delay=delay)):
                row = affinity.stop(app, *cpus, {})
            binaries = dict(checks=affinity.digest(app), library=affinity.digest(app.with_name("Http11.dll")))
            affinity.emit(dict(binaries=binaries, **row))
    finally:
        os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and two Linux CPUs")
    os.environ["WORKER_CLOCK"] = "cpu"
    work = args.work.resolve()
    app = args.app.resolve() if args.app else build(work / "probe", instrument_copy=instrument_copy)
    cfg = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if cfg["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC missing")
    if args.native:
        with patch.object(affinity, "observe", observe):
            ok = affinity.run(app, work / "tree", json.loads((work / "graph.json").read_text()))
        raise SystemExit(int(not ok))
    controls(app)
