"""Follow the paused .NET writer to the listener's slot release (#235)."""
import argparse
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .. import capture as stop

HERE = Path(__file__).parent
MODES = ("none", "forward", "slot")
FIELDS = ("entered", "cancel", "returned", "disposed", "closed", "released")


def instrument_copy(library, app):
    stop.instrument_copy(library, app)
    shutil.copy(HERE / "Paused.cs", library / "Http11")
    stop.instrument(library / "HttpResponseBody.cs", [
        ("Completion? trace;", "Completion? trace;\n    bool paused;"),
        ("buffer.Fill(length, writer, chunked);", """buffer.Fill(length, writer, chunked);
                    if (length == 16 * 1024 * 1024 && buffer.Written.Span[0] == (byte)'1')
                    {
                        paused = true;
                        Paused.Track(destination);
                    }"""),
        ("trace?.Disposed();", "trace?.Disposed();\n                if (paused) Paused.Disposed();"),
    ])
    stop.instrument(library / "Application.cs", [
        ("static state => ((CancellationTokenSource)state!).Cancel(), lifetime);",
         """static state => {
                var pair = ((Stream stream, CancellationTokenSource source))state!;
                Paused.Forward(pair.stream, pair.source);
            }, (stream, lifetime));"""),
    ])
    stop.instrument(library / "Server.cs", [
        ("idle.Release(slot);", """bool paused = Paused.Owns(accepted);
                        if (paused) await Paused.Closed();
                        idle.Release(slot);"""),
        ("addresses?.Release(index);", """addresses?.Release(index);
                        if (paused) Paused.Released();"""),
    ])
    stop.instrument(app / "ShutdownProbe.cs", [
        ("WorkerClock.Dump();", "Paused.Dump();\n        WorkerClock.Dump();"),
    ])


observe_stop = stop.observe


def observe(app, mode, *, delay="none"):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "exit"
        with patch.dict(os.environ, EXIT_DELAY=delay, EXIT_TRACE=str(path)):
            row = observe_stop(app, mode)
        if path.exists():
            label, header, counters = path.read_text().split(" ", 2)
            if header != f"mode={delay}":
                raise ValueError("wrong exit control")
            row["exit"] = stop.decisions.record(label + " " + counters, "exit", FIELDS)
        row["stop_delay"] = delay
        return row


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
    app = args.app.resolve() if args.app else stop.build(work / "probe", instrument_copy=instrument_copy)
    cfg = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if cfg["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC missing")
    if args.native:
        with patch.object(stop.affinity, "observe", observe):
            ok = stop.affinity.run(app, work / "tree", json.loads((work / "graph.json").read_text()))
        raise SystemExit(int(not ok))
    with patch.object(stop, "CONTROLS", MODES), patch.object(stop, "observe", observe):
        stop.controls(app)
