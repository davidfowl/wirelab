"""Vary only the host worker minimum in one binary per runtime."""
from pathlib import Path
import sys

from ..build import instrument, prepare, publish


def build(folder):
    host = prepare(folder)
    instrument(host / "Program.cs", [
        ("var target = Serve(queued);", """var target = Serve(queued);
ThreadPool.GetMinThreads(out int workers, out int io);
int drained = ThreadPool.ThreadCount;"""),
        ("var prep =", """string mode = Environment.GetEnvironmentVariable("WIRELAB_WORKERS") ?? "";
if (mode is not ("default" or "four" or "omit")) throw new InvalidDataException();
int before = 0, oldIO = 0, returnedWorkers = 0;
var prep ="""),
        ('Expect("armed");', '''Expect("armed");
    long decision = Stopwatch.GetTimestamp();
    if (mode != "default")
    {
        ThreadPool.GetMinThreads(out before, out oldIO);
        if (mode == "four" && !ThreadPool.SetMinThreads(4, oldIO))
            throw new InvalidOperationException("Cannot set worker minimum");
    }'''),
        ("long returned = Stopwatch.GetTimestamp();",
         """long returned = Stopwatch.GetTimestamp();
    returnedWorkers = ThreadPool.ThreadCount;"""),
        ("new Window(offer, start,", "new Window(offer, decision, start,"),
        ("new Report(prep,", "new Report(mode, before, oldIO, workers, io, returnedWorkers, drained, prep,"),
    ])
    instrument(host / "Archive.cs", [
        ("Window(long offer,", "Window(long offer, long decision,"),
        ("record Report(", """record Report(string mode, int before, int oldIO, int workers, int io,
              int returnedWorkers, int drained, """),
    ])
    publish(folder, host)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
