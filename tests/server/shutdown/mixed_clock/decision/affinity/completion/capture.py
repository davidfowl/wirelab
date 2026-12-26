"""Observe the end of the lease without adding a task continuation."""
import argparse
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ....probe import ROOT, build, instrument
from ... import capture as decisions
from .. import capture as affinity

HERE = Path(__file__).parent
FIELDS = "resetStart resetEnd clearing outside atExit sampled disposing atDispose disposed".split()


def instrument_copy(library, app):
    # The old diagnostic copies individual projects into a temporary tree.
    # Copy the application's current GC policy there too.
    shutil.copy(ROOT / "Directory.Build.props", library.parents[1])
    decisions.instrument_copy(library, app)
    shutil.copy(HERE / "Completion.cs", library / "Http11")
    instrument(library / "HttpResponseBody.cs", [
        ("Wire.ResponseBuffer buffer;", "Wire.ResponseBuffer buffer;\n    Completion? trace;"),
        ("buffer.Fill(length, writer, chunked);", """buffer.Fill(length, writer, chunked);
                    if (length == 16 * 1024 * 1024)
                        trace = Completion.For(buffer.Written.Span[0] - '0');"""),
        ("buffer.Reset();", "trace?.ResetStart();\n                buffer.Reset();\n                trace?.ResetEnd();"),
        ("busy = false;", "trace?.Clearing();\n                busy = false;"),
        ("pending?.TrySetResult();\n            }", """pending?.TrySetResult();
            }
            trace?.Outside();"""),
        ("buffer.Dispose();", """trace?.Disposing();
                buffer.Dispose();
                trace?.Disposed();"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("var report = ReportAsync(pending, id);", """Completion.For(id - '0')?.Track(pending);
                        var report = ReportAsync(pending, id);"""),
        ("Decision.Dump();", "Completion.Dump();\n        Decision.Dump();"),
    ])


def observe(app, mode):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "lease"
        with patch.dict(os.environ, LEASE_TRACE=str(path)):
            row = decisions.observe(app, mode)
        if path.exists():
            gc, second, third = path.read_text().splitlines()
            row["gc"] = decisions.record(gc, "gc", ("server",))["server"]
            row["completion"] = {k: decisions.record(line, "writer" + k, FIELDS)
                                 for k, line in (("2", second), ("3", third))}
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--native", action="store_true", help="use prepared tree and graph in work")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2" or len(os.sched_getaffinity(0)) < 2:
        parser.error("use DOTNET_PROCESSOR_COUNT=2 and at least two CPUs")
    work = args.work.resolve()
    app = build(work / "probe", instrument_copy=instrument_copy)
    config = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
    if config["runtimeOptions"]["configProperties"]["System.GC.Server"] is not True:
        raise ValueError("server GC missing")
    if args.native:
        with patch.object(affinity, "observe", observe):
            ok = affinity.run(app, work / "tree", json.loads((work / "graph.json").read_text()))
        raise SystemExit(int(not ok))
    for hold in decisions.HOLDS:
        affinity.emit(observe(app, hold))
