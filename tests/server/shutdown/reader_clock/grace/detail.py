"""Add the reader 3 transport trace to the disposable #277 .NET assembly."""
from pathlib import Path
import shutil

from tests.server.admission.probe import instrument
from ..build import build as build_readers


def trace_third(library: Path, app: Path):
    shutil.copy(Path(__file__).with_name("Detail.cs"), library / "Http11")
    instrument(library / "Http11/Clock.cs", [
        ("int id;", "int id;\n    internal bool Third => id == 3;"),
        ("frequency = Stopwatch.Frequency, delay_ms = delay,",
         """frequency = Stopwatch.Frequency, delay_ms = delay,
            detail = GraceDetail.Snapshot(Volatile.Read(ref Grace.fired)),"""),
    ])
    instrument(library / "Application.cs", [
        ("static state => ((CancellationTokenSource)state!).Cancel(), lifetime);",
         """state =>
            {
                var target = (CancellationTokenSource)state!;
                if (trace.Third) GraceDetail.Propagate(target);
                else target.Cancel();
            }, lifetime);"""),
    ])
    instrument(library / "Wire.cs", [
        ("try { end = await transport.ReadAsync(ReadWindow, readToken); }",
         """try
        {
            if (Trace?.Third == true)
                end = await new GraceDetail.Receive(transport, ReadWindow, readToken);
            else
                end = await transport.ReadAsync(ReadWindow, readToken);
        }"""),
    ])


def build(work: Path) -> Path:
    return build_readers(work, before_build=trace_third)
