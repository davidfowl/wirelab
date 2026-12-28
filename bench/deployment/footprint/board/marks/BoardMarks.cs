using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;

// Compiled into a disposable diagnostic library. The host arms the
// recorder after the seed PUT and reads it after the last reuse GET.
public sealed class BoardMarks
{
    static BoardMarks?[]? peers;
    static int requests, attached, finished;
    readonly int port;
    readonly long[] stamps;
    int next;

    BoardMarks(int port)
    {
        this.port = port;
        stamps = new long[checked(4 * requests)];
    }

    internal static BoardMarks? Attach(Socket? socket)
    {
        var slots = Volatile.Read(ref peers);
        if (slots is null) return null;
        int index = Interlocked.Increment(ref attached) - 1;
        if (index >= slots.Length || socket?.RemoteEndPoint is not IPEndPoint endpoint)
            throw new InvalidOperationException();
        return slots[index] = new BoardMarks(endpoint.Port);
    }

    // One connection owner appends in request order. Publish its whole
    // recording only after all four stamps for the final reuse GET.
    internal void Mark()
    {
        stamps[next++] = Stopwatch.GetTimestamp();
        if (next == stamps.Length) Interlocked.Increment(ref finished);
    }

    public static void Control()
    {
        while (Console.ReadLine() is { } command)
        {
            if (command == "dump" && peers is { } slots)
            {
                if (!SpinWait.SpinUntil(() => Volatile.Read(ref finished) == slots.Length, 5000))
                    throw new InvalidDataException("incomplete recording");
                foreach (var item in slots)
                {
                    if (item == null || item.next != item.stamps.Length) throw new InvalidDataException();
                    Console.WriteLine($"{item.port} {string.Join(' ', item.stamps)}");
                }
                Console.WriteLine("done");
                return;
            }
            if (peers != null || command.Split(' ') is not ["arm", var count, var samples]
                || Stopwatch.Frequency != 1_000_000_000) throw new InvalidDataException();
            requests = int.Parse(samples);
            Volatile.Write(ref peers, new BoardMarks?[int.Parse(count)]);
            Console.WriteLine($"armed {Environment.ProcessorCount}");
        }
    }
}

sealed partial class Wire
{
    BoardMarks? recording;
}
