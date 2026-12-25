// Compiled only into the temporary copy of Http11. One process per trial.
using System;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;

public static class StopTrace
{
    public static int GraceMs, DelayMs;
    public static string DelayAt = "report";
    public static long Received, Arm, Armed, CancelCallback, TransportDone, WriteObserved;
    public static long BufferStart, BufferEnd;
    public static long WorkersJoined, Joined, Returned;

    // Keep the socket identity even after Dispose. A slot index alone
    // cannot identify the writer, and another worker may finish last.
    internal sealed class Worker(Socket socket)
    {
        internal readonly int Port = ((IPEndPoint)socket.RemoteEndPoint!).Port;
        internal long SessionDone, DisposeStart, DisposeEnd, Released, Exited;

        internal Task BeforeRelease(bool expired) =>
            expired && DelayAt == "release" ? Task.Delay(DelayMs) : Task.CompletedTask;

        // Insert one guard on either side of the existing using declaration.
        // Reverse disposal order brackets Socket.Dispose even on an exception.
        internal readonly struct Mark(Worker worker, bool after) : IDisposable
        {
            public void Dispose()
            {
                if (after) worker.DisposeEnd = Stopwatch.GetTimestamp();
                else worker.DisposeStart = Stopwatch.GetTimestamp();
            }
        }
    }

    internal static Worker[] Workers = [];

    public static void BeforeReport()
    {
        long ready = Stopwatch.GetTimestamp();
        if (DelayAt == "report" && DelayMs != 0) Thread.Sleep(DelayMs);
        long reporting = Stopwatch.GetTimestamp();
        // Keep console I/O out of the cancellation and transport callbacks.
        Console.Error.WriteLine($"stop128 frequency={Stopwatch.Frequency} grace={GraceMs} " +
            $"received={Received} arm={Arm} armed={Armed} cancel_callback={CancelCallback} " +
            $"buffer_start={BufferStart} buffer_end={BufferEnd} " +
            $"transport_done={TransportDone} write_observed={WriteObserved} workers_joined={WorkersJoined} " +
            $"joined={Joined} returned={Returned} ready={ready} reporting={reporting}");
        foreach (var w in Workers)
            Console.Error.WriteLine($"worker port={w.Port} session_done={w.SessionDone} " +
                $"dispose_start={w.DisposeStart} dispose_end={w.DisposeEnd} released={w.Released} exited={w.Exited}");
    }
}
