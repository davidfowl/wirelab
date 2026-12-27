#nullable enable
using System.Collections.Concurrent;

// One admission credit per worker, including work that has not started.
// Stop submissions and drain the listener before calling Dispose.
sealed class BlockingWorkers : IDisposable
{
    readonly BlockingCollection<Action> jobs;
    readonly SemaphoreSlim available;
    readonly Thread[] threads;
    int started;

    internal int Started => Volatile.Read(ref started);

    public BlockingWorkers(int count, bool startOnDemand = false)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(count);
        jobs = new(count);
        available = new(count, count);
        threads = new Thread[count];
        if (startOnDemand) return;
        try
        {
            StartUpTo(count);
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    void StartUpTo(int target)
    {
        // A long-lived worker must not capture the first submitter's context.
        using var flow = ExecutionContext.IsFlowSuppressed() ? default : ExecutionContext.SuppressFlow();
        while (started < target)
        {
            var thread = new Thread(Run) { IsBackground = true };
            thread.Start();
            threads[started] = thread;
            Volatile.Write(ref started, started + 1);
        }
    }

    void Run()
    {
        // Return to the worker's clean context after each dependency call.
        // A consuming iterator can retain its last Current while it waits.
        var clean = ExecutionContext.Capture()!;
        while (jobs.TryTake(out var job, Timeout.Infinite))
        {
            ExecutionContext.Run(clean, static state => ((Action)state!)(), job);
            job = null;
        }
    }

    // Null means busy. The operation must observe cancellation itself.
    public Task? TryRun(Action<CancellationToken> operation, CancellationToken token)
    {
        if (!available.Wait(0)) return null;
        try
        {
            // Count every reserved slot before publishing this job. Earlier jobs
            // keep their credit until they return. Started workers stay alive.
            int active = Started;
            if (active < threads.Length && active < threads.Length - available.CurrentCount)
            {
                lock (threads)
                    StartUpTo(threads.Length - available.CurrentCount);
            }

            var completion = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            jobs.Add(() => Execute(operation, token, completion));
            return completion.Task;
        }
        catch
        {
            available.Release();
            throw;
        }
    }

    void Execute(Action<CancellationToken> operation, CancellationToken token, TaskCompletionSource completion)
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
    }

    public void Dispose()
    {
        jobs.CompleteAdding();
        for (int i = 0; i < Started; i++) threads[i].Join();
        jobs.Dispose();
        available.Dispose();
    }
}
