using Http11;
using System.Buffers;
using System.Text;

sealed class LiveJob
{
    sealed class Job
    {
        public string State = "running";
        public int Count;
        public TaskCompletionSource? Changed;
        public string Status => $"{State} {Count}\n";
    }

    readonly Lock gate = new();
    Job current = new() { State = "idle" };

    public async ValueTask<HttpResponse> HandleAsync(HttpRequest request, HttpRequestBody body)
    {
        if (request.Path == "/jobs" && request.Method == "POST") return await UploadAsync(body);
        if (request.Method != "GET")
            return new(405) { Headers = { new("Allow", request.Path == "/jobs" ? "GET, POST" : "GET") } };

        await body.DrainAsync();
        Job job;
        lock (gate)
        {
            job = current;
            if (request.Path == "/jobs") return HttpResponse.Text(job.Status);
        }
        // A new POST can replace current without taking over an older event stream.
        var response = HttpResponse.Stream((output, token) => EventsAsync(job, output, token));
        response.Headers.Add(new("Content-Type", "text/event-stream"));
        return response;
    }

    async ValueTask<HttpResponse> UploadAsync(HttpRequestBody body)
    {
        Job job;
        lock (gate)
        {
            if (current.State == "running") return new(409);
            current = job = new Job();
        }

        int count = 0;
        byte[]? buffer = null;
        try
        {
            buffer = ArrayPool<byte>.Shared.Rent(8192);
            int size;
            while ((size = await body.ReadAsync(buffer)) != 0)
            {
                int lines = buffer.AsSpan(0, size).Count((byte)'\n');
                if (lines == 0) continue;
                count += lines;
                Publish(job, "running", count);
            }
        }
        catch
        {
            Publish(job, "aborted", count);
            throw;
        }
        finally
        {
            if (buffer != null) ArrayPool<byte>.Shared.Return(buffer, clearArray: true);
        }
        // RFC 9112 §7.1. Zero from the reader includes the final trailer boundary.
        Publish(job, "done", count);
        return HttpResponse.Text(job.Status);
    }

    void Publish(Job job, string state, int count)
    {
        lock (gate)
        {
            job.State = state;
            job.Count = count;
            job.Changed?.TrySetResult();
            job.Changed = null;
        }
    }

    async ValueTask EventsAsync(Job job, HttpResponseBody output, CancellationToken token)
    {
        while (true)
        {
            string message;
            Task? changed;
            lock (gate)
            {
                // Subscribe with the snapshot so a change during the flush
                // cannot be lost. Slow readers see the latest count.
                message = $"data: {job.State} {job.Count}\n\n";
                changed = job.State == "running"
                    ? (job.Changed ??= new(TaskCreationOptions.RunContinuationsAsynchronously)).Task
                    : null;
            }

            await output.WriteAsync(Encoding.UTF8.GetByteCount(message), bytes => Encoding.UTF8.GetBytes(message, bytes));
            await output.FlushAsync();
            if (changed == null) return;
            // The response deadline belongs to this observer alone.
            await changed.WaitAsync(token);
        }
    }
}
