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

// Let the worker start another read and then serve a different peer while
// the watcher is still inside Cancel on the original read.
using var oldPeer = new CancellationTokenSource();
using var newPeer = new CancellationTokenSource();
using var cancelling = new ManualResetEventSlim();
using var finish = new ManualResetEventSlim();
var guard = TimeSpan.FromSeconds(10);
var original = slot.Wait(oldPeer.Token);
long stamp = slot.Since;
using var callback = original.Register(() =>
{
    cancelling.Set();
    if (!finish.Wait(guard)) throw new TimeoutException("Worker did not advance");
});
var watcher = Task.Run(() => slot.Close(stamp));
try
{
    if (!cancelling.Wait(guard)) throw new TimeoutException("Watcher did not cancel");
    slot.Resume();
    slot.Wait(oldPeer.Token).ThrowIfCancellationRequested();
    slot.Resume();
    slot.Release();
    current = slot.Wait(newPeer.Token);
    current.ThrowIfCancellationRequested();
}
finally
{
    finish.Set();
    await watcher;
}
oldPeer.Token.ThrowIfCancellationRequested();
current.ThrowIfCancellationRequested();
newPeer.Cancel();
if (!current.IsCancellationRequested)
    throw new InvalidOperationException("Replacement lost its own cancellation");
slot.Resume();
slot.Release();
Console.WriteLine("Slot reuse during cancellation passed");

sealed class Clock : TimeProvider
{
    long milliseconds;
    public override long TimestampFrequency => 1000;
    public override long GetTimestamp() => milliseconds += 100;
}

// IdleSlots.cs calls this from Server.cs, which this program does not compile.
// Only a timer that throws reaches it, and the clocks here never throw.
static class Wire
{
    internal static void TimerlessPause(TimeSpan wanted) =>
        throw new InvalidOperationException($"The watcher lost its timer for {wanted}");
}
