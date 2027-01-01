"""Trace reader two on disposable copies of the staggered .NET shutdown host."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from tests.server.admission.probe import instrument
from ..build import build as build_readers


def trace_second(library: Path, app: Path):
    shutil.copy(Path(__file__).with_name("Receipt.cs"), library / "Http11")
    instrument(library / "Http11/Clock.cs", [
        ("sealed class ReaderClock", "sealed partial class ReaderClock"),
        ("result, settled, outcome", """result, settled, outcome,
        mode = Second ? selected : "none", inputDone, holdStart, holdEnd, writeStart, writeDone"""),
    ])
    instrument(app / "ShutdownProbe.cs", [
        ("else await body.DrainAsync();", """else
                {
                    await body.DrainAsync();
                    await body.Trace.InputDone();
                }"""),
    ])
    instrument(library / "Application.cs", [
        ("""else await deadline.WriteAsync(transport, output.Written[headStart..], only);
""", """else
        {
            if (Trace.Second)
            {
                if (placement != BodyWrite.Combined || headStart != 0)
                    throw new InvalidDataException("Expected one combined reply");
                await Trace.BeforeWrite();
                Trace.WriteStart();
            }
            await deadline.WriteAsync(transport, output.Written[headStart..], only);
            if (Trace.Second) Trace.WriteDone();
        }
"""),
    ])


def build(work: Path) -> Path:
    return build_readers(work, before_build=trace_second)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        build(Path(tmp))
