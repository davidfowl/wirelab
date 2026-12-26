// Test assembly only. One paused write, one stop, no reuse before dump.
using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

public static class Paused
{
    static readonly string? delay = Environment.GetEnvironmentVariable("EXIT_DELAY");
    static NetworkStream? stream;
    static Socket? socket;
    static long entered, cancel, returned, disposed, closed, released;

    public static void Track(Stream destination)
    {
        var network = (NetworkStream)destination;
        Volatile.Write(ref socket, network.Socket);
        Volatile.Write(ref stream, network);
    }

    public static bool Owns(Socket accepted) => ReferenceEquals(Volatile.Read(ref socket), accepted);

    public static void Forward(Stream destination, CancellationTokenSource lifetime)
    {
        if (!ReferenceEquals(Volatile.Read(ref stream), destination))
        {
            lifetime.Cancel();
            return;
        }
        entered = Stopwatch.GetTimestamp();
        if (delay == "forward") Thread.Sleep(1200);
        cancel = Stopwatch.GetTimestamp();
        lifetime.Cancel();
        Volatile.Write(ref returned, Stopwatch.GetTimestamp());
    }

    public static void Disposed() => disposed = Stopwatch.GetTimestamp();

    public static async ValueTask Closed()
    {
        closed = Stopwatch.GetTimestamp();
        if (delay == "slot") await Task.Delay(1200);
    }

    public static void Released() => released = Stopwatch.GetTimestamp();

    public static void Dump() => File.WriteAllText(Environment.GetEnvironmentVariable("EXIT_TRACE")!,
        $"exit mode={delay} entered={entered} cancel={cancel} returned={Volatile.Read(ref returned)} " +
        $"disposed={disposed} closed={closed} released={released}");
}
