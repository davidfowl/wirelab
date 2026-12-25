using System.Diagnostics;
using System.Globalization;
using Http11;

sealed class Messages(TimeSpan timeout, CancellationToken stopping)
{
    const int Limit = 8192;
    readonly Lock gate = new();
    long version;
    ReadOnlyMemory<byte> latest;
    TaskCompletionSource? changed;

    public async ValueTask<HttpResponse> PublishAsync(HttpRequestBody body)
    {
        if (body.ContentLength > Limit) return new(413);
        // For chunked uploads, reserve one extra byte to observe overflow.
        var bytes = new byte[body.ContentLength ?? (Limit + 1)];
        int size = 0;
        while (size < bytes.Length)
        {
            int count = await body.ReadAsync(bytes.AsMemory(size));
            if (count == 0) break;
            size += count;
            if (size > Limit) return new(413);
        }
        await body.DrainAsync();
        lock (gate)
        {
            latest = bytes.AsMemory(0, size);
            version++;
            changed?.TrySetResult();
            changed = null;
        }
        return new(204);
    }

    public async ValueTask<HttpResponse> PollAsync(string query, CancellationToken deadline)
    {
        const string prefix = "?after=";
        if (!query.StartsWith(prefix, StringComparison.Ordinal) ||
            !long.TryParse(query.AsSpan(prefix.Length), NumberStyles.None, CultureInfo.InvariantCulture, out var after))
            return new(400);

        using var wait = CancellationTokenSource.CreateLinkedTokenSource(stopping, deadline);
        long start = Stopwatch.GetTimestamp();
        while (true)
        {
            Task signal;
            lock (gate)
            {
                // Observe the version and subscribe under the same lock.
                // The snapshot is immutable, so a slow poller never blocks a publisher.
                if (version > after) return new(200, latest);
                signal = (changed ??= new(TaskCreationOptions.RunContinuationsAsynchronously)).Task;
            }
            var remaining = timeout - Stopwatch.GetElapsedTime(start);
            if (remaining <= TimeSpan.Zero) return new(204);
            try { await signal.WaitAsync(remaining, wait.Token); }
            catch (TimeoutException) { return new(204); }
            catch (OperationCanceledException) when (stopping.IsCancellationRequested && !deadline.IsCancellationRequested)
            {
                return new(204);
            }
        }
    }
}
