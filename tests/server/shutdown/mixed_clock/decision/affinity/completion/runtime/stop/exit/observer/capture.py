"""Move task reads from deadline callback to joined report in a test copy."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
from unittest.mock import patch

from .. import capture as paused
from ..capture import stop

PLACEMENTS = ("inline", "joined")
CONTROLS = ("none", "sample")


def instrument_copy(library, app, *, placement):
    paused.instrument_copy(library, app)
    stop.instrument(library / "Http11/Decision.cs", [
        ("Task? task;", """static readonly bool pause = Environment.GetEnvironmentVariable("SAMPLE_DELAY") == "sample";
    Task? task;"""),
        ("status = pending.Status;", """if (this == Second && pause) Thread.Sleep(1200);
        status = pending.Status;"""),
    ])
    if placement == "joined":
        stop.instrument(library / "Server.cs", [("                Decision.Sample();\n", "")])
        joined = "long joined = System.Diagnostics.Stopwatch.GetTimestamp();"
        stop.instrument(app / "ShutdownProbe.cs", [(joined, joined + "\n        Decision.Sample();")])
    elif placement != "inline":
        raise ValueError("unknown observer placement")


def observe(app, mode, *, placement, delay="none"):
    if mode != "none" or delay not in CONTROLS:
        raise ValueError("only the ordinary writer schedule can move task samples")
    with patch.dict(os.environ, SAMPLE_DELAY=delay):
        row = paused.observe(app, mode)
    row.update(placement=placement, stop_delay=delay)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("placement", choices=PLACEMENTS)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and two Linux CPUs")
    os.environ["WORKER_CLOCK"] = "cpu"
    work = args.work.resolve()
    hook = partial(instrument_copy, placement=args.placement)
    app = args.app.resolve() if args.app else stop.build(work / args.placement, instrument_copy=hook)
    cfg = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if cfg["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC missing")
    driver = partial(observe, placement=args.placement)
    if args.native:
        with patch.object(stop.affinity, "observe", driver):
            ok = stop.affinity.run(app, work / "tree", json.loads((work / "graph.json").read_text()))
        raise SystemExit(int(not ok))
    with patch.object(stop, "CONTROLS", CONTROLS), patch.object(stop, "observe", driver):
        stop.controls(app)
