namespace Simulation;

// Time moves only when the test says so. Timers fire on the calling thread,
// in order of their due time, so a run with the same script is the same run.
sealed class ManualClock : TimeProvider
{
    readonly List<ManualTimer> timers = [];
    long now;

    public override long GetTimestamp() => Volatile.Read(ref now);
    public override long TimestampFrequency => TimeSpan.TicksPerSecond;
    public override DateTimeOffset GetUtcNow() =>
        new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero) + TimeSpan.FromTicks(Volatile.Read(ref now));

    public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
    {
        var timer = new ManualTimer(this, callback, state);
        lock (timers) timers.Add(timer);
        timer.Change(dueTime, period);
        return timer;
    }

    /// <summary>Time passes but no timer fires, as when the thread pool is busy.</summary>
    public bool HoldTimers;

    public TimeSpan Elapsed => TimeSpan.FromTicks(Volatile.Read(ref now));

    /// <summary>Deliver the one callback due at this timestamp without advancing time.</summary>
    public void FireEarly(TimeSpan dueAt)
    {
        if (dueAt <= Elapsed) throw new ArgumentOutOfRangeException(nameof(dueAt));
        ManualTimer timer;
        lock (timers) timer = timers.Single(t => t.Due == dueAt.Ticks);
        timer.Fire(); // Consume the arm before invoking the callback, as Advance does.
    }

    public void Advance(TimeSpan by)
    {
        long target = now + by.Ticks;
        while (!HoldTimers)
        {
            ManualTimer? next = null;
            lock (timers)
                foreach (var timer in timers)
                    if (timer.Due <= target && (next is null || timer.Due < next.Due)) next = timer;
            if (next is null) break;
            // A callback sees the time it was due, not the end of the step.
            Volatile.Write(ref now, Math.Max(now, next.Due));
            next.Fire();
        }
        Volatile.Write(ref now, target);
    }

    sealed class ManualTimer(ManualClock owner, TimerCallback callback, object? state) : ITimer
    {
        internal long Due = long.MaxValue;

        public bool Change(TimeSpan dueTime, TimeSpan period)
        {
            if (period != Timeout.InfiniteTimeSpan && period != TimeSpan.Zero) throw new NotSupportedException("periodic timer");
            Due = dueTime == Timeout.InfiniteTimeSpan ? long.MaxValue : owner.GetTimestamp() + dueTime.Ticks;
            return true;
        }

        internal void Fire()
        {
            Due = long.MaxValue;
            callback(state);
        }

        public void Dispose()
        {
            Due = long.MaxValue;
            lock (owner.timers) owner.timers.Remove(this);
        }

        public ValueTask DisposeAsync()
        {
            Dispose();
            return ValueTask.CompletedTask;
        }
    }
}
