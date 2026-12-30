using System;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using Http11;

// The command reader is the only publisher. Use the library's Pressure.cs
// transition for the CPU axis alone. Its clock and the listener's memory
// clock are sampled separately. They can straddle a publication.
sealed class CpuPacing(Pressure.Limits limits, TimeSpan lifetime)
{
    sealed record Reading(Pressure State, long Published);
    Reading? latest;

    Pressure Current(Reading? reading, long now)
    {
        if (reading is null) return default;
        var age = Stopwatch.GetElapsedTime(reading.Published, now);
        return age >= TimeSpan.Zero && age < lifetime ? reading.State : default;
    }

    public void Publish(uint cpu)
    {
        long now = Stopwatch.GetTimestamp();
        var next = Current(latest, now).Sample(limits, cpu, 0)!.Value;
        Volatile.Write(ref latest, new Reading(next, now));
    }

    public void Unavailable() => Volatile.Write(ref latest, null);
    public AdmissionMode Mode => Current(Volatile.Read(ref latest), Stopwatch.GetTimestamp()).Mode;
}

sealed class Work(CpuPacing? pacing, bool costly)
{
    static readonly HttpResponse Ok = new(200, "ok"u8.ToArray())
    {
        Headers = { new("Content-Type", "text/plain; charset=utf-8") }
    };
    long started, shortWait, longWait, completed;

    // Read after all clients finish for a consistent total.
    public string Stats() =>
        $"{Volatile.Read(ref started)} {Volatile.Read(ref shortWait)} {Volatile.Read(ref longWait)} {Volatile.Read(ref completed)}";

    public async ValueTask<HttpResponse> GetAsync(ProjectedRequest request, CancellationToken token)
    {
        Interlocked.Increment(ref started);
        // Latch once. A new sample cannot extend a wait. The existing slot
        // bounds concurrency and the wait consumes no dedicated thread.
        switch (pacing?.Mode)
        {
            case AdmissionMode.Drain:
                Interlocked.Increment(ref shortWait);
                await WaitAsync(2, token);
                break;
            case AdmissionMode.Refuse:
                Interlocked.Increment(ref longWait);
                await WaitAsync(8, token);
                break;
        }
        token.ThrowIfCancellationRequested();
        if (costly) Compute();
        Interlocked.Increment(ref completed);
        return Ok;
    }

    static async ValueTask WaitAsync(int milliseconds, CancellationToken token)
    {
        var duration = TimeSpan.FromMilliseconds(milliseconds);
        long start = Stopwatch.GetTimestamp();
        var remaining = duration;
        do
        {
            await Task.Delay((int)Math.Ceiling(remaining.TotalMilliseconds), token);
            remaining = duration - Stopwatch.GetElapsedTime(start);
        } while (remaining > TimeSpan.Zero);
    }

    static void Compute()
    {
        // Fixed dependent arithmetic, checked before returning the same two bytes.
        uint value = 1;
        for (uint i = 0; i < 300_000; i++)
            value = unchecked(value * 31 + i);
        if (value != 3_198_037_489u) throw new InvalidOperationException("wrong work result");
    }
}
