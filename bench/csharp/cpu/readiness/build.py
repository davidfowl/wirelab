"""Keep the read await and cancellation token in a disposable library copy."""
from pathlib import Path
import shutil
import sys

from ...idle_buffers.build import ROOT, build_probe

HERE = Path(__file__).parent
READ = "try { end = await transport.ReadAsync(ReadWindow, readToken); }"
OBSERVE = """try
        {
            if (!active && transport is NetworkStream stream && ReadWatch.Watching(stream.Socket))
            {
                var pending = transport.ReadAsync(ReadWindow, readToken);
                if (pending.IsCompleted) throw new InvalidOperationException("Expected pending read");
                ReadWatch.Pending.Set();
                end = await pending;
                if (end > 0) ReadWatch.Record();
            }
            else end = await transport.ReadAsync(ReadWindow, readToken);
        }"""
WATCH = """
public static class ReadWatch
{
    public static int Port;
    public static volatile bool Armed;
    public static readonly ManualResetEventSlim Pending = new();
    public static Socket? Peer;
    public static long Resume;
    public static bool OnPool;

    internal static bool Watching(Socket socket)
    {
        if (!Armed || ((System.Net.IPEndPoint)socket.RemoteEndPoint!).Port != Port) return false;
        if (Interlocked.CompareExchange(ref Peer, socket, null) != null) return false;
        return true;
    }

    internal static void Record()
    {
        long stamp = System.Diagnostics.Stopwatch.GetTimestamp();
        OnPool = Thread.CurrentThread.IsThreadPoolThread;
        Volatile.Write(ref Resume, stamp);
    }
}
"""


def build(work):
    anchor = "// One instance owns the unread bytes"
    work.mkdir(parents=True, exist_ok=True)
    worker = work / "BlockingWorkers.cs.in"
    shutil.copy(ROOT / "examples/blocking/BlockingWorkers.cs", worker)
    build_probe(work, [HERE / "Program.cs.in", worker],
                [("Wire.cs", anchor, WATCH + "\n" + anchor), ("Wire.cs", READ, OBSERVE)])


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
