"""Instrument a disposable copy of the Linux transport used by the trial."""
from pathlib import Path
import sys

from ..limit import config
from ..run import driver

OBSERVATIONS = """
// Diagnostic host only. Keep one complete send per reply in this trial.
// Ports join the two loopback clocks in memory and never enter the archive.
public static class ReplyMarks
{
    static readonly long[] Stamps = new long[3 * CAPACITY];
    static int count;

    internal static void Record(int port, long start, long stop, bool full)
    {
        if (!full) throw new InvalidOperationException("expected one successful send");
        int i = 3 * (Interlocked.Increment(ref count) - 1);
        Stamps[i] = port;
        Stamps[i + 1] = start;
        Volatile.Write(ref Stamps[i + 2], stop);
    }

    public static void Export()
    {
        if (Stopwatch.Frequency != 1_000_000_000 || 3 * Volatile.Read(ref count) != Stamps.Length)
            throw new InvalidOperationException();
        for (int i = 2; i < Stamps.Length; i += 3)
            if (Volatile.Read(ref Stamps[i]) == 0) throw new InvalidOperationException();
        // Joining all 294,003 numbers at once exhausted the limited heap
        // during post-drain export. Bound the temporary formatting space.
        const int chunk = 384;
        for (int i = 0; i < Stamps.Length; i += chunk)
        {
            if (i != 0) Console.Write(',');
            int size = Math.Min(chunk, Stamps.Length - i);
            Console.Write(string.Join(",", new ArraySegment<long>(Stamps, i, size)));
        }
        Console.WriteLine();
    }
}
"""


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("review the probe against the comparison sources")
    return text.replace(old, new)


def instrument(tree):
    config.instrument(tree)
    app = tree / "comparison/boundary/csharp/Program.cs"
    sample = '    if (command == "collect")'
    app.write_text(once(app.read_text(), sample, '''    if (command == "sends")
    {
        ReplyMarks.Export();
        continue;
    }
''' + sample))
    source = tree / "src/csharp/SocketWatch.cs"
    text = once(source.read_text(), "        bool watched;", """        bool watched;
        int remotePort;""")
    text = once(text, "                int sent;", """                if (remotePort == 0)
                    remotePort = ((System.Net.IPEndPoint)Stream.Socket.RemoteEndPoint!).Port;
                long started, returned;
                int sent;""")
    for arg in ("pair", "source.Span"):
        send = f"sent = Stream.Socket.Send({arg}, SocketFlags.None, out status);"
        text = once(text, send, f"""started = Stopwatch.GetTimestamp();
                    {send}
                    returned = Stopwatch.GetTimestamp();""")
    text = once(text, "                else started = Stopwatch.GetTimestamp();", """                else
                {
                    started = Stopwatch.GetTimestamp();""")
    marker = "                if (status == SocketError.WouldBlock)"
    text = once(text, marker, """                }
                ReplyMarks.Record(remotePort, started, returned,
                    status == SocketError.Success && sent == source.Length + rest.Length);
""" + marker)
    capacity = 1 + driver.PEERS * (driver.WAVES + 2)  # one seeding PUT
    source.write_text(text + OBSERVATIONS.replace("CAPACITY", str(capacity)))


if __name__ == "__main__":
    instrument(Path(sys.argv[1]))
