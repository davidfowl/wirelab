"""Sample thread clocks around the real .NET response buffer reset."""
import argparse
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import capture as parent
from ..capture import affinity, build, decisions, instrument

HERE = Path(__file__).parent
FIELDS = "worker begin cpu charged wait slices end cpuBegin cpuEnd".split()
SCHEDULER = {"charged", "wait", "slices"}
POINTS = ("check", "before", "after")
DELAYS = ("sleep", "cpu")


def instrument_copy(library, app):
    parent.instrument_copy(library, app)
    shutil.copy(HERE / "WorkerClock.cs", library / "Http11")
    instrument(app / "Program.cs", [("MixedClock.Hold =", "WorkerClock.Prepare();\nMixedClock.Hold =")])
    instrument(library / "Http11/Decision.cs", [
        ("passed = success;", """passed = success;
        (this == Second ? WorkerClock.Second : WorkerClock.Third).Checked();"""),
    ])
    instrument(library / "Http11/Completion.cs", [
        ("public void ResetStart() => resetStart = Stopwatch.GetTimestamp();",
         """WorkerClock Worker => this == second ? WorkerClock.Second : WorkerClock.Third;
    public void ResetStart()
    {
        Worker.Before();
        resetStart = Stopwatch.GetTimestamp();
        Worker.Delay();
    }"""),
        ("public void ResetEnd() => resetEnd = Stopwatch.GetTimestamp();",
         """public void ResetEnd()
    {
        resetEnd = Stopwatch.GetTimestamp();
        Worker.After();
    }"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("Completion.Dump();", "WorkerClock.Dump();\n        Completion.Dump();"),
    ])


def observe(app, mode, delay="none"):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "runtime"
        with patch.dict(os.environ, WORKER_TRACE=str(path), RESET_DELAY=delay):
            row = parent.observe(app, mode)
        if path.exists():
            clock, observed, *samples = path.read_text().splitlines()
            if clock != os.getenv("WORKER_CLOCK", "both") or observed != delay or len(samples) != 6:
                raise ValueError("wrong clock trace")
            row["worker_clock"] = clock
            fields = set(FIELDS) - SCHEDULER if clock == "cpu" else FIELDS
            row["delay"] = observed
            it = iter(samples)
            row["runtime"] = {key: {k: decisions.record(next(it), k, fields) for k in POINTS}
                              for key in ("2", "3")}
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--native", action="store_true", help="use a fresh tree and graph in work")
    parser.add_argument("--cpu-only", action="store_true", help="omit worker scheduler reads")
    parser.add_argument("--app", type=Path, help="reuse this instrumented build")
    args = parser.parse_args()
    os.environ["WORKER_CLOCK"] = "cpu" if args.cpu_only else "both"
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and at least two CPUs")
    work = args.work.resolve()
    app = args.app.resolve() if args.app else build(work / "probe", instrument_copy=instrument_copy)
    cfg = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if cfg["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC missing")
    if args.native:
        with patch.object(affinity, "observe", observe):
            ok = affinity.run(app, work / "tree", json.loads((work / "graph.json").read_text()))
        raise SystemExit(int(not ok))
    for hold in decisions.HOLDS:
        affinity.emit(observe(app, hold))
    for delay in DELAYS:
        affinity.emit(observe(app, "none", delay))
