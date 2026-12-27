using System.Runtime.CompilerServices;

const int capacity = 4;
var timeout = TimeSpan.FromSeconds(10);

foreach (bool onDemand in new[] { false, true })
{
    CheckLifetime(onDemand, timeout);
    using var workers = new BlockingWorkers(capacity, startOnDemand: onDemand);
    CheckStarted(0);
    // Threads started during submission must not retain the first caller's context.
    var caller = new AsyncLocal<object?>();
    caller.Value = new object();
    try { await Batch(2); }
    finally { caller.Value = null; }
    await Batch(capacity, race: true);

    using var cancel = new CancellationTokenSource();
    using var running = new ManualResetEventSlim();
    var job = Submit(token =>
    {
        running.Set();
        if (!token.WaitHandle.WaitOne(timeout)) throw new TimeoutException();
        token.ThrowIfCancellationRequested();
    }, cancel.Token);
    if (!running.Wait(timeout)) throw new TimeoutException("Job did not start");
    cancel.Cancel();
    await ExpectCancellation(job);
    await ExpectCancellation(Submit(_ => throw new InvalidOperationException("Started cancelled job"), cancel.Token));
    await Batch(capacity);

    var failure = new IOException("Dependency failed");
    try
    {
        await Submit(_ => throw failure).WaitAsync(timeout);
        throw new InvalidOperationException("Missing failure");
    }
    catch (IOException error) when (ReferenceEquals(error, failure)) { }
    await Batch(capacity);
    Console.WriteLine($"startOnDemand={onDemand} passed startup, contention and recovery");

    void CheckStarted(int peak)
    {
        if (workers.Started != (onDemand ? peak : capacity))
            throw new InvalidOperationException($"Unexpected worker count {workers.Started}");
    }

    Task Submit(Action<CancellationToken> work, CancellationToken token = default) =>
        workers.TryRun(work, token) ?? throw new InvalidOperationException("Lost a worker");

    async Task ExpectCancellation(Task task)
    {
        try
        {
            await task.WaitAsync(timeout);
            throw new InvalidOperationException("Missing cancellation");
        }
        catch (OperationCanceledException error) when (task.IsCanceled && error.CancellationToken == cancel.Token) { }
    }

    async Task Batch(int count, bool race = false)
    {
        using var entered = new SemaphoreSlim(0);
        using var release = new ManualResetEventSlim();
        var sites = new int[count];
        int calls = 0, inherited = 0;
        void Hold(CancellationToken token)
        {
            if (caller.Value != null) Interlocked.Increment(ref inherited);
            if (Thread.CurrentThread.IsThreadPoolThread) throw new InvalidOperationException("Pool worker");
            sites[Interlocked.Increment(ref calls) - 1] = Environment.CurrentManagedThreadId;
            entered.Release();
            if (!release.Wait(timeout, token)) throw new TimeoutException("Missing release");
        }

        var accepted = new List<Task>();
        try
        {
            if (race)
            {
                // Dedicated submitters avoid starving a small thread pool at the barrier.
                using var gate = new Barrier(16);
                var attempts = Enumerable.Range(0, gate.ParticipantCount).Select(_ =>
                    Task.Factory.StartNew(() =>
                    {
                        if (!gate.SignalAndWait(timeout)) throw new TimeoutException("Submit barrier");
                        return workers.TryRun(Hold, default);
                    }, CancellationToken.None, TaskCreationOptions.LongRunning, TaskScheduler.Default));
                var results = await Task.WhenAll(attempts).WaitAsync(timeout);
                accepted.AddRange(results.OfType<Task>());
                if (accepted.Count != count) throw new InvalidOperationException("Wrong admission count");
            }
            for (int i = 1; i <= count; i++)
            {
                if (!race) accepted.Add(Submit(Hold));
                if (!await entered.WaitAsync(timeout)) throw new TimeoutException("Missing worker");
                if (count == 2) CheckStarted(i);
            }
            CheckStarted(count);
            if (inherited != 0) throw new InvalidOperationException("Worker inherited submitter context");
            if (sites.Distinct().Count() != count || accepted.Any(task => task.IsCompleted))
                throw new InvalidOperationException("Expected distinct, occupied workers");
        }
        finally
        {
            release.Set();
            await Task.WhenAll(accepted).WaitAsync(timeout);
        }
        if (calls != count) throw new InvalidOperationException("Unexpected execution count");
    }
}

static void CheckLifetime(bool onDemand, TimeSpan limit)
{
    using var worker = new BlockingWorkers(1, startOnDemand: onDemand);
    var marker = new AsyncLocal<object?>();
    int first = 0;
    bool inherited = false;
    RunOne(worker, _ =>
    {
        first = Environment.CurrentManagedThreadId;
        marker.Value = new object();
    }, limit);
    RunOne(worker, _ =>
    {
        if (first != Environment.CurrentManagedThreadId)
            throw new InvalidOperationException("Expected the same worker");
        inherited = marker.Value != null;
    }, limit);

    // Completion may wake us before the worker has returned to its idle loop.
    // Do not submit a sentinel job: it could displace a retained callback.
    var reference = LastJob(worker, limit);
    var spin = new SpinWait();
    for (int i = 0; i < 32 && reference.IsAlive; i++)
    {
        spin.SpinOnce();
        GC.Collect();
    }
    if (inherited || reference.IsAlive)
        throw new InvalidOperationException($"Inherited context={inherited}, retained job={reference.IsAlive}");
}

[MethodImpl(MethodImplOptions.NoInlining)]
static WeakReference LastJob(BlockingWorkers worker, TimeSpan limit)
{
    var payload = new object();
    var reference = new WeakReference(payload);
    RunOne(worker, _ => GC.KeepAlive(payload), limit);
    return reference;
}

static void RunOne(BlockingWorkers worker, Action<CancellationToken> work, TimeSpan limit)
{
    var job = worker.TryRun(work, default) ?? throw new InvalidOperationException("Missing capacity");
    job.WaitAsync(limit).GetAwaiter().GetResult();
}
