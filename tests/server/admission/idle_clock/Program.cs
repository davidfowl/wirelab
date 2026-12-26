using System.Numerics;

// Check the shipping conversion against Scale.lean's two inequalities
// without relying on another implementation of integer division.
long[] rates = [1, 100, 999, 1000, 1001, 1500, 1999, 32768, 3_579_545,
                10_000_000, 1_000_000_000, long.MaxValue - 807, long.MaxValue];
long[] origins = [long.MinValue, -500, -2, -1, 0, long.MaxValue - 10];
int exact = 0, overflow = 0;
foreach (long hz in rates)
foreach (long origin in origins)
{
    var provider = new Clock(hz, origin);
    var stamps = new IdleSlots.IdleClock(provider);
    void Check(ulong ticks)
    {
        provider.Timestamp = unchecked(origin + (long)ticks);
        BigInteger numerator = (BigInteger)ticks * 1000;
        BigInteger limit = ((BigInteger)long.MaxValue + 1) * hz;
        long ms;
        try { ms = stamps.Now(); }
        catch (OverflowException) when (numerator >= limit)
        {
            overflow++;
            return;
        }
        BigInteger lower = (BigInteger)ms * hz;
        if (ms < 0 || lower > numerator || numerator >= lower + hz)
            throw new InvalidDataException($"{hz} Hz, origin {origin}, {ticks} ticks gave {ms} ms");
        exact++;
    }

    for (ulong ticks = 0; ticks <= 2000; ticks++) Check(ticks);
    foreach (ulong ticks in new ulong[] { long.MaxValue, 1UL << 63, ulong.MaxValue }) Check(ticks);
    foreach (int ms in new[] { 1, 99, 100, 101, 999, 1000 })
    {
        ulong edge = (ulong)(((BigInteger)hz * ms + 999) / 1000);
        Check(edge - 1);
        Check(edge);
        Check(edge + 1);
    }
}
Console.WriteLine($"{exact} whole millisecond samples, {overflow} out-of-range samples rejected");

// Stagger construction so accidentally giving each slot its own epoch
// cannot pass by sampling the same timestamp on every Add.
var clock = new Clock(1500, -150);
var watcher = new IdleSlots(null!, 2, default, clock);
var first = watcher.Add(0);
clock.Timestamp += 45;
var second = watcher.Add(1);
first.Wait(default);
second.Wait(default);
if (first.Since != 30 || second.Since != first.Since)
    throw new InvalidDataException("Slots disagree on the listener epoch");
first.Release();
second.Release();

sealed class Clock(long frequency, long origin) : TimeProvider
{
    public long Timestamp = origin;
    public override long GetTimestamp() => Timestamp;
    public override long TimestampFrequency => frequency;
}

// IdleSlots.cs calls this from Server.cs, which this program does not compile.
// Only a timer that throws reaches it, and the clocks here never throw.
static class Wire
{
    internal static void TimerlessPause(TimeSpan wanted) =>
        throw new InvalidOperationException($"The watcher lost its timer for {wanted}");
}
