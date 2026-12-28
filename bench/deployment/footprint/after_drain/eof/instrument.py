"""Mark actual read outcomes independently of the candidate's decision bit."""
from pathlib import Path
import sys


def edit(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise ValueError(f"review {path.name}: {before}")
    path.write_text(text.replace(before, after))


def instrument(tree, arm):
    src = tree / "src/csharp"
    watch = src / "SocketWatch.cs"
    server = src / "Server.cs"
    key = "    internal volatile bool PeerEnded;"
    edit(watch, key, key + """
    // Each socket has a single reader. Record the first readiness and EOF
    // before FIN. Subsequent drain reads cannot justify the earlier decision.
    internal int Marks;
    internal bool Draining;
    internal void Mark(int digit) => Marks = Marks * 10 + digit;
""")
    edit(watch, "            // Like nginx, take a short read", """            if (status == SocketError.Success && !destination.IsEmpty)
            {
                if (Stream.Draining) Interlocked.Add(ref DrainProbe.Discarded, count);
                else if (count == 0 && Stream.Marks <= 1) Stream.Mark(2);
            }
            // Like nginx, take a short read""")
    promote = "w.ReceiveEnded = true;" if arm == "mutant" else ""
    edit(src / "Wire.cs", "                await ready;", """                int result = await ready;
                if (result == 0 && transport is WatchedStream w)
                {
                    if (w.Marks == 0) w.Mark(1);
                    """ + promote + """
                }""")
    fin = "                    socket.Shutdown(SocketShutdown.Send);"
    edit(server, fin, fin + """
                    var observed = (WatchedStream)stream;
                    observed.Mark(3);""")
    skip = "                    if (watched is WatchedStream { ReceiveEnded: true }) return;"
    if arm != "stock":
        edit(server, skip, skip.removesuffix(" return;") + """
                    {
                        DrainProbe.Record(observed, 4, 0);
                        return;
                    }""")
    start = "                    // A linked source would time its delay by the system clock."
    edit(server, start, """                    observed.Draining = true;
                    long baseline = GC.GetAllocatedBytesForCurrentThread();
""" + start)
    rent = "                    byte[] discard = ArrayPool<byte>.Shared.Rent(Limits.ReadBufferBytes);"
    edit(server, rent, rent + """
                    long setup = GC.GetAllocatedBytesForCurrentThread() - baseline;""")
    end = "                    finally { ArrayPool<byte>.Shared.Return(discard, clearArray: true); }"
    edit(server, end, end + """
                    DrainProbe.Record(observed, 5, setup);""")
    with watch.open("a") as source:
        source.write("""
public static class DrainProbe
{
    public static int Skipped, Drained, Confirmed, Last;
    public static long Bytes, Discarded;
    internal static void Record(WatchedStream stream, int action, long setup)
    {
        // 2 then 3, optionally preceded by 1. Independent of ReceiveEnded.
        if (stream.Marks is 23 or 123) Interlocked.Increment(ref Confirmed);
        stream.Mark(action);
        Volatile.Write(ref Last, stream.Marks);
        Interlocked.Add(ref Bytes, setup);
        if (action == 4) Interlocked.Increment(ref Skipped);
        else Interlocked.Increment(ref Drained);
    }
}
""")
    key = '    if (command == "collect")'
    edit(tree / "comparison/boundary/csharp/Program.cs", key, """    if (command == "drains")
    {
        Console.WriteLine($"{DrainProbe.Skipped} {DrainProbe.Drained} {DrainProbe.Bytes} {DrainProbe.Discarded} {DrainProbe.Confirmed} {DrainProbe.Last}");
        continue;
    }
""" + key)


if __name__ == "__main__":
    instrument(Path(sys.argv[1]), sys.argv[2])
