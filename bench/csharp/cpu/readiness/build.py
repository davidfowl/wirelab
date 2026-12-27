"""Keep the read await and cancellation token in a disposable library copy."""
from pathlib import Path
import shutil
import sys

from ...idle_buffers.build import ROOT, build_probe

HERE = Path(__file__).parent
READY = "var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);"
READ = "end = await transport.ReadAsync(ReadWindow, readToken);"
# Arm only once readiness is pending. The timestamp follows the positive
# receive, so an empty readiness result can never count as a completed read.
OBSERVE = """
                if (transport is NetworkStream stream && ReadWatch.Watching(stream.Socket))
                {
                    if (ready.IsCompleted) throw new InvalidOperationException("Expected pending readiness");
                    ReadWatch.Pending.Set();
                }"""
RESUME = """
            if (waiting is not null && end > 0 && transport is NetworkStream peer &&
                ReferenceEquals(peer.Socket, ReadWatch.Peer))
                ReadWatch.Record();"""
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
    # The probe measures .NET pool dispatch. Select NetworkStream explicitly
    # even on Linux, where a listener can otherwise use its own socket watch.
    program = work / "Program.cs.in"
    source = (HERE / program.name).read_text()
    start = "using var listener = new TcpListener"
    if source.count(start) != 1:
        raise ValueError("review readiness probe startup")
    program.write_text(source.replace(start, 'AppContext.SetSwitch("Http11.PortableSockets", true);\n' + start))
    build_probe(work, [program, worker], [
        ("Wire.cs", anchor, WATCH + "\n" + anchor),
        ("Wire.cs", READY, READY + OBSERVE),
        ("Wire.cs", READ, READ + RESUME),
    ])


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
