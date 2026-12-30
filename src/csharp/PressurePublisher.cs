using System;
using System.Threading;

namespace Http11;

/// <summary>Opt-in admission control shared by listeners in one resource domain.
/// The host publishes once at the end of each sampling interval. Requests only
/// read the latest decision. See spec/OVERLOAD.md for the sampling contract.</summary>
public sealed class AdmissionPressure
{
    sealed record Reading(Pressure State, long Published);

    readonly Pressure.Limits limits;
    readonly TimeProvider clock;
    readonly TimeSpan maxAge;
    readonly Lock writer = new();
    Reading? latest;

    /// <summary>Thresholds in thousandths of the CPU or memory budget.
    /// Require 0 ≤ low &lt; drain &lt; refuse ≤ 1000, 1–65535 consecutive cool
    /// samples for recovery and a positive lifetime for a reading.</summary>
    public AdmissionPressure(uint low, uint drain, uint refuse, uint recoverySamples,
        TimeSpan maxAge, TimeProvider? clock = null)
    {
        limits = new(low, drain, refuse, recoverySamples);
        if (!limits.Valid) throw new ArgumentException("Invalid pressure thresholds or recovery count.");
        ArgumentOutOfRangeException.ThrowIfLessThanOrEqual(maxAge, TimeSpan.Zero);
        this.maxAge = maxAge;
        this.clock = clock ?? TimeProvider.System;
    }

    /// <summary>Publish a fresh pair in thousandths. Saturate actual overruns at
    /// 1000 before calling. A value above 1000 means missing telemetry.</summary>
    public void Publish(uint cpu, uint memory)
    {
        lock (writer)
        {
            long now = clock.GetTimestamp();
            Pressure previous = Current(latest, now);
            Pressure next = previous.Sample(limits, cpu, memory)!.Value;
            Volatile.Write(ref latest, new Reading(next, now));
        }
    }

    /// <summary>Discard the last observation and return to fixed limits.</summary>
    public void Unavailable()
    {
        lock (writer) Volatile.Write(ref latest, null);
    }

    // A stalled publisher cannot hold Refuse indefinitely. A later publisher
    // also starts from Open after a gap, even if no request saw the expiry.
    Pressure Current(Reading? reading, long now)
    {
        if (reading is null) return default;
        TimeSpan age = clock.GetElapsedTime(reading.Published, now);
        return age >= TimeSpan.Zero && age < maxAge ? reading.State : default;
    }

    internal AdmissionMode Mode => Current(Volatile.Read(ref latest), clock.GetTimestamp()).Mode;
}
