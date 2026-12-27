#nullable enable
using System.Collections.Concurrent;

// Example host boundary for a synchronous dependency. Admit at most one
// outstanding operation per worker, including anything not yet started.
// Call Dispose only after the listener has drained and submissions stopped.
sealed class BlockingWorkers : IDisposable
{
    readonly BlockingCollection<Action> jobs;
    readonly SemaphoreSlim available;
    readonly Thread[] threads;

    public BlockingWorkers(int count)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(count);
        jobs = new(count);
        available = new(count, count);
        threads = new Thread[count];
        for (int i = 0; i < count; i++)
        {
            threads[i] = new Thread(Run) { IsBackground = true };
            threads[i].Start();
        }
    }

    void Run()
    {
        foreach (var job in jobs.GetConsumingEnumerable()) job();
    }

    // Null means busy. The operation must observe cancellation itself.
    // Releasing credit before the dependency returns would admit excess work.
    public Task? TryRun(Action<CancellationToken> operation, CancellationToken token)
    {
        if (!available.Wait(0)) return null;
        var completion = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        jobs.Add(() =>
        {
            try
            {
                token.ThrowIfCancellationRequested();
                operation(token);
            }
            catch (OperationCanceledException error) when (error.CancellationToken == token && token.IsCancellationRequested)
            {
                available.Release();
                completion.SetCanceled(token);
                return;
            }
            catch (Exception error)
            {
                available.Release();
                completion.SetException(error);
                return;
            }
            available.Release();
            completion.SetResult();
        });
        return completion.Task;
    }

    public void Dispose()
    {
        jobs.CompleteAdding();
        foreach (var thread in threads) thread.Join();
        jobs.Dispose();
        available.Dispose();
    }
}
