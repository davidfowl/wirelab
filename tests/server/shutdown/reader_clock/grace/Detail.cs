// Only the disposable olderFixed.expire probe uses this awaiter. ReaderClock
// assigns reader 3 when its body budget starts, before its first body read.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.CompilerServices;
using System.Threading;
using System.Threading.Tasks;

internal static class GraceDetail
{
    static readonly int delay = Environment.GetEnvironmentVariable("WIRELAB_HOLD_THIRD") == "1" ? 400 : 0;
    static long propagating, cancelled;
    static Receive? last;

    internal static void Propagate(CancellationTokenSource lifetime)
    {
        // Observe notification on this connection, separately from entry
        // into the shared grace callback. No extra source or deadline.
        using var marker = lifetime.Token.Register(static () =>
            Volatile.Write(ref cancelled, Stopwatch.GetTimestamp()));
        Volatile.Write(ref propagating, Stopwatch.GetTimestamp());
        lifetime.Cancel();
    }

    // Keep the original ValueTask, cancellation token and single GetResult.
    // OnCompleted adds a managed delegate and can change scheduling. The
    // notification time bounds completion from above, not kernel readiness.
    internal sealed class Receive : INotifyCompletion
    {
        readonly ValueTaskAwaiter<int> awaiter;
        readonly CancellationToken token;
        internal readonly long issued;
        internal long registered, notified, resuming, resumed, finished;
        internal string status = "";

        internal Receive(Stream stream, Memory<byte> window, CancellationToken token)
        {
            this.token = token;
            last = this;
            issued = Stopwatch.GetTimestamp();
            awaiter = stream.ReadAsync(window, token).GetAwaiter();
        }

        public Receive GetAwaiter() => this;
        public bool IsCompleted => awaiter.IsCompleted;

        public void OnCompleted(Action continuation)
        {
            registered = Stopwatch.GetTimestamp();
            awaiter.OnCompleted(() =>
            {
                notified = Stopwatch.GetTimestamp();
                if (token.IsCancellationRequested && delay != 0) Thread.Sleep(delay);
                resuming = Stopwatch.GetTimestamp();
                continuation();
            });
        }

        public int GetResult()
        {
            resumed = Stopwatch.GetTimestamp();
            try
            {
                int bytes = awaiter.GetResult();
                status = bytes == 0 ? "eof" : "data";
                return bytes;
            }
            catch (OperationCanceledException) { status = "cancelled"; throw; }
            catch { status = "failed"; throw; }
            finally { finished = Stopwatch.GetTimestamp(); }
        }
    }

    // Dump after the listener and adapter have joined. Only the last
    // transport read can be the one interrupted by grace in this schedule.
    internal static object Snapshot(long entered) => new
    {
        id = 3, delay_ms = delay, entered,
        propagating = Volatile.Read(ref propagating), cancelled = Volatile.Read(ref cancelled),
        issued = last?.issued ?? 0, registered = last?.registered ?? 0,
        notified = last?.notified ?? 0, resuming = last?.resuming ?? 0,
        resumed = last?.resumed ?? 0, finished = last?.finished ?? 0, status = last?.status ?? ""
    };
}
