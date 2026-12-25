using Http11;

sealed class TaskBoard
{
    const int MaxBytes = 1024;
    sealed record Entry(ReadOnlyMemory<byte> Text, string Tag);
    readonly Entry?[] entries = new Entry?[9];
    readonly Lock gate = new();
    long revision;

    public async ValueTask<HttpResponse> HandleAsync(HttpRequest request, HttpRequestBody body)
    {
        if (request.Path.Length != "/tasks/1".Length || request.Path[^1] is < '1' or > '9')
            return new(404);
        int index = request.Path[^1] - '1';
        if (request.Method is not ("GET" or "HEAD" or "PUT" or "DELETE"))
            return new(405) { Headers = { new("Allow", "GET, HEAD, PUT, DELETE") } };

        // This example accepts a single condition, with one strong tag or *.
        // The library normalizes names and preserves separate header lines.
        HttpField? condition = null;
        foreach (var field in request.Headers)
        {
            if (field.Name is not ("if-match" or "if-none-match")) continue;
            if (condition != null || !Supported(field)) return new(400);
            condition = field;
        }

        ReadOnlyMemory<byte> text = default;
        if (request.Method == "PUT")
        {
            if (body.ContentLength > MaxBytes) return new(413);
            // A chunked request gets one extra byte to detect overflow. Wait
            // for the trailer terminator before making the new entry visible.
            var bytes = new byte[body.ContentLength ?? MaxBytes + 1];
            int used = 0;
            while (!body.IsComplete)
            {
                used += await body.ReadAsync(bytes.AsMemory(used));
                if (used > MaxBytes) return new(413);
            }
            if (used == 0) return new(400);
            text = bytes.AsMemory(0, used);
        }
        else await body.DrainAsync();

        // RFC 9110 §13.2. Evaluate the condition and commit under the same
        // lock. Readers retain immutable bytes even if another PUT wins.
        lock (gate)
        {
            var entry = entries[index];
            if (request.Method is "GET" or "HEAD")
            {
                if (condition is { Name: "if-match" }) return new(400);
                if (entry == null) return new(404);
                if (condition is { Value: "*" } || condition?.Value == entry.Tag)
                    return new(304) { Headers = { new("ETag", entry.Tag) } };
                return new(200, entry.Text)
                {
                    Headers = { new("Content-Type", "text/plain"), new("ETag", entry.Tag) }
                };
            }

            if (condition is not HttpField guard)
                return new(428) { Headers = { new("Cache-Control", "no-store") } };
            if (guard.Name == "if-none-match")
            {
                if (request.Method != "PUT" || guard.Value != "*") return new(400);
                if (entry != null) return new(412);
            }
            else if (guard.Value != entry?.Tag) return new(412);

            if (request.Method == "DELETE")
            {
                entries[index] = null;
                return new(204);
            }
            // Keep the counter outside the entry so deletion cannot revive a stale tag.
            string tag = $"\"{checked(++revision):x}\"";
            entries[index] = new(text, tag);
            return new(entry == null ? 201 : 204) { Headers = { new("ETag", tag) } };
        }
    }

    static bool Supported(HttpField field)
    {
        if (field.Value == "*") return field.Name == "if-none-match";
        // RFC 9110 §8.8.3, restricted here to printable ASCII.
        return field.Value.AsSpan() is ['"', .. var tag, '"']
            && !tag.ContainsAnyExceptInRange('!', '~') && !tag.Contains('"');
    }
}
