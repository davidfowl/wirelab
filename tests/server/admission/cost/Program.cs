// #119. Isolate the slot bookkeeping from the socket and async state machine.
var slot = new IdleSlots.Slot(new Clock());
using var lifetime = new CancellationTokenSource();
var connection = lifetime.Token;
const int rounds = 10_000;

long Measure(int count)
{
    long start = GC.GetAllocatedBytesForCurrentThread();
    for (int i = 0; i < count; i++)
    {
        slot.Wait(connection).ThrowIfCancellationRequested();
        slot.Resume();
    }
    return GC.GetAllocatedBytesForCurrentThread() - start;
}

Measure(rounds);
long bytes = Measure(rounds);
Console.WriteLine($"{rounds} warm Wait/Resume pairs allocated {bytes} bytes");
if (bytes != 0) throw new InvalidOperationException("Idle waits allocated after warmup");

// Include the cost of creating the linked source on a fresh slot. Exclude
// sockets, the time provider and the connection's own lifetime source.
long firstWait = 0;
for (int i = 0; i < rounds; i++)
{
    var fresh = new IdleSlots.Slot(TimeProvider.System);
    using var owner = new CancellationTokenSource();
    long start = GC.GetAllocatedBytesForCurrentThread();
    fresh.Wait(owner.Token);
    fresh.Resume();
    firstWait += GC.GetAllocatedBytesForCurrentThread() - start;
    fresh.Release();
}
Console.WriteLine($"First wait averaged {(double)firstWait / rounds:F1} bytes per connection");

// A read can already have returned bytes when the watcher selects its stamp.
// Cancelling that wait must leave the rest of the connection usable.
var selected = slot.Wait(connection);
long seen = slot.Since;
slot.Close(seen);
slot.Resume();
if (!selected.IsCancellationRequested || connection.IsCancellationRequested)
    throw new InvalidOperationException("Retirement must cancel only the selected wait");

var next = slot.Wait(connection);
long stale = slot.Since;
slot.Close(seen);
next.ThrowIfCancellationRequested();
slot.Resume();
slot.Release();

// Slot reuse must disconnect both the old watcher and the old lifetime.
using var replacement = new CancellationTokenSource();
var current = slot.Wait(replacement.Token);
slot.Close(stale);
lifetime.Cancel();
current.ThrowIfCancellationRequested();
replacement.Cancel();
if (!current.IsCancellationRequested)
    throw new InvalidOperationException("Replacement lifetime did not stop its read");
slot.Resume();
slot.Release();
Console.WriteLine("Selected wait, stale selection and slot reuse passed");

sealed class Clock : TimeProvider
{
    long milliseconds;
    public override long TimestampFrequency => 1000;
    public override long GetTimestamp() => milliseconds += 100;
}
