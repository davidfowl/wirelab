// The sample has one credit per worker. Use one worker to expose any lost credit.
using var workers = new BlockingWorkers(1);
using var cancel = new CancellationTokenSource();
using var entered = new ManualResetEventSlim();
using var finish = new ManualResetEventSlim();
var timeout = TimeSpan.FromSeconds(10);

Task Submit(Action<CancellationToken> job, CancellationToken token = default) =>
    workers.TryRun(job, token) ?? throw new InvalidOperationException("Capacity lost");

var running = Submit(token =>
{
    entered.Set();
    // Model a dependency that observes cancellation only at its next checkpoint.
    if (!finish.Wait(timeout)) throw new TimeoutException();
    token.ThrowIfCancellationRequested();
}, cancel.Token);
try
{
    if (!entered.Wait(timeout)) throw new TimeoutException();
    cancel.Cancel();
    if (running.IsCompleted || workers.TryRun(_ => { }, default) != null)
        throw new InvalidOperationException("Released a busy worker");
}
finally
{
    finish.Set();
}
await ExpectCancellation(running);
await ExpectCancellation(Submit(_ => throw new InvalidOperationException("Already canceled"), cancel.Token));

var failure = new IOException("dependency failed");
try
{
    await Submit(_ => throw failure).WaitAsync(timeout);
    throw new InvalidOperationException("Missing exception");
}
catch (IOException e) when (ReferenceEquals(e, failure)) { }
await Submit(_ => { }).WaitAsync(timeout);
Console.WriteLine("Capacity recovered after cancellation and failure.");

async Task ExpectCancellation(Task job)
{
    try
    {
        await job.WaitAsync(timeout);
        throw new InvalidOperationException("Missing cancellation");
    }
    catch (OperationCanceledException e) when (job.IsCanceled && e.CancellationToken == cancel.Token) { }
}
