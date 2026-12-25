// Compiled only in a temporary copy of the C# library. One trace per
// accepted connection. The client uses its local port to match the trace.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading.Tasks;

sealed class ReuseTrace
{
    static readonly int GatePort = int.Parse(Environment.GetEnvironmentVariable("REUSE_GATE_PORT")!);
    readonly int port;
    readonly List<(long At, string Name, long Value)> events = [];

    internal ReuseTrace(Socket peer)
    {
        port = ((IPEndPoint)peer.RemoteEndPoint!).Port;
        Mark("accepted", Stopwatch.Frequency);
    }

    internal void Mark(string name, long value = 0) =>
        events.Add((Stopwatch.GetTimestamp(), name, value));

    // Only the positive control waits. The HTTP session has already
    // unwound, but the socket is still open and the worker owns it.
    internal async Task BeforeDispose(Socket peer)
    {
        if (port == GatePort)
        {
            Mark("hold");
            Console.Error.WriteLine($"hold {port}");
            long start = Stopwatch.GetTimestamp();
            while (peer.Available == 0 && Stopwatch.GetElapsedTime(start) < TimeSpan.FromSeconds(2))
                await Task.Delay(1);
        }
        Mark("disposing", peer.Available);
    }

    internal void Released()
    {
        Mark("released");
        // No console I/O on the measured path before closing the socket.
        foreach (var e in events)
            Console.Error.WriteLine($"reuse {port} {e.At} {e.Name} {e.Value}");
    }
}
