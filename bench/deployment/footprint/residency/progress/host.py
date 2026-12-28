"""Add application entry marks to the private Native AOT comparison host."""
from pathlib import Path
import sys

from ..limit import config
from ..run import driver

HANDLER = "var listening = HttpServer.ListenAsync(options, (request, _) => ValueTask.FromResult(Handle(request)));"
LOOP = "while (Console.ReadLine() is { } command)\n{"

RECORD = """if (System.Diagnostics.Stopwatch.Frequency != 1_000_000_000) throw new InvalidOperationException();
var entries = new long[CAPACITY];
int next = 0;
var listening = HttpServer.ListenAsync(options, (request, _) =>
{
    // The PUT that seeds the store does not belong to any GET wave.
    if (request.Method == "GET")
    {
        long entered = System.Diagnostics.Stopwatch.GetTimestamp();
        int index = Interlocked.Increment(ref next) - 1;
        Volatile.Write(ref entries[index], entered);
    }
    return ValueTask.FromResult(Handle(request));
});"""

DUMP = """
    if (command == "entries")
    {
        if (Volatile.Read(ref next) != entries.Length) throw new InvalidDataException();
        // Only after every reply has been checked and every peer closed.
        for (int i = 0; i < entries.Length; i++)
            if (Volatile.Read(ref entries[i]) <= 0) throw new InvalidDataException();
        Console.WriteLine(string.Join(",", entries));
        continue;
    }
"""


def instrument(tree):
    config.instrument(tree)
    source = tree / "comparison/boundary/csharp/Program.cs"
    text = source.read_text()
    if text.count(HANDLER) != 1 or text.count(LOOP) != 1:
        raise ValueError("review diagnostic listener")
    capacity = driver.PEERS * (driver.WAVES + 2)
    source.write_text(text.replace(HANDLER, RECORD.replace("CAPACITY", str(capacity)))
                      .replace(LOOP, LOOP + DUMP))


if __name__ == "__main__":
    instrument(Path(sys.argv[1]))
