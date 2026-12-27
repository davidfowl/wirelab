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
    # The third reader is in the request body. Only wrap a positive-size
    # receive, since a zero-byte readiness result does not establish EOF.
    read = """end = await (late is not null && input.Length == 0
                ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));"""
    instrument(library / "Wire.cs", [
        (read, f"""if (Trace?.Third == true && late is null)
                end = await new GraceDetail.Receive(transport, ReadWindow, readToken);
            else
                {read}"""),
    ])


def build(work: Path) -> Path:
    return build_readers(work, before_build=trace_third)
