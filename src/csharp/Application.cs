using System;
using System.Buffers;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Http11;

sealed partial class Wire
{
    // Hosted connections already have validated options. Only callers
    // without server settings need defaults for shared wire operations.
    readonly ServerOptions options = settings;
    readonly CancellationToken draining = stopping;

    // ServeConnectionAsync borrows the stream, even when it is a NetworkStream.
    internal static Task RunAsync(Stream stream, ServerOptions settings, Func<ServerApplication> createApplication,
        CancellationToken cancellation) =>
        settings.ConnectionBudget is { } budget
            ? RunHostedAsync(stream, settings, createApplication, cancellation, budget)
            : RunSessionAsync(stream, settings, createApplication, cancellation, default, slot: null);

    // #448. Only caller-supplied streams come through here. A listener has
    // already paid for every slot, including the socket drain after HTTP.
    static async Task RunHostedAsync(Stream stream, ServerOptions settings,
        Func<ServerApplication> createApplication, CancellationToken cancellation, ConnectionBudget budget)
    {
        using var reservation = budget.Reserve(1);
        await RunSessionAsync(stream, settings, createApplication, cancellation, default, slot: null);
    }

    // Only the TCP listener owns the half-close and drain after the HTTP session.
    static Task RunAsync(Stream stream, ServerOptions settings, Func<ServerApplication> createApplication,
        CancellationToken cancellation, CancellationToken draining, IdleSlots.Slot slot) =>
        RunSessionAsync(stream, settings, createApplication, cancellation, draining, slot);

    static async Task RunSessionAsync(Stream stream, ServerOptions settings, Func<ServerApplication> createApplication,
        CancellationToken cancellation, CancellationToken draining, IdleSlots.Slot? slot)
    {
        // A linked source would time its deadlines by the system clock.
        using var lifetime = new CancellationTokenSource(Timeout.InfiniteTimeSpan, settings.TimeProvider);
        using var cancelled = cancellation.UnsafeRegister(
            static state => ((CancellationTokenSource)state!).Cancel(), lifetime);
        using var connection = new Wire(stream, lifetime.Token, settings, draining) { idleSlot = slot, hostCancellation = cancellation };
        try
        {
            await connection.Session(lifetime, createApplication);
            // Session answers a refusal itself. The compiled handler is pinned
            // by lean/EOFIL.lean, so record what it leaves open here.
            connection.Settle(ExchangeOutcome.Rejected);
        }
        catch (Exception ex)
        {
            var outcome = connection.StoppedOutcome(ex, cancellation.IsCancellationRequested);
            connection.Settle(outcome);
            if (connection.CutReply || connection.Replying && outcome is ExchangeOutcome.ResponseTimeout or ExchangeOutcome.BodyTimeout
                or ExchangeOutcome.HandlerTimeout or ExchangeOutcome.Cancelled) slot?.Abandon();
            // A reply that will not be sent may still have work behind it, such as an exchange
            // of Proxy with the origin. The token is all that can end it.
            try { lifetime.Cancel(); }
            catch (AggregateException) { } // The application's own callback failed.
            // #53, RFC 9112 §§8 and 9.6. A failed producer leaves an incomplete
            // response. End HTTP here so the listener can send FIN and discard
            // late input. A throw would skip that drain and can reset the peer.
            // #193. Even when elapsed time changes the counter, a producer
            // throw with a live token still takes the normal half-close path.
            bool producerFailed = (outcome == ExchangeOutcome.ApplicationFailed || ex is ApplicationFailure) &&
                connection.phase is ExchangeOutcome.ResponseTimeout or ExchangeOutcome.BodyTimeout or ExchangeOutcome.HandlerTimeout;
            if (slot != null && (producerFailed || ex is HttpRequestBody.ReadFailure)) return;
            if (ex is not EndOfStreamException) throw;
        }
    }

    static bool CloseAfterRequest(bool closing, bool complete) => closing || !complete;

    internal async Task<bool> DispatchAsync(HandlerApplication app, RequestHead head, HttpField[] headers,
        BodyBuffer? stage, HttpField[] endFields, CancellationTokenSource lifetime,
        ReadOnlyMemory<byte> data)
    {
        bool close = head.Close;
        int headStart;
        BodyWrite placement;
        HttpResponse? streaming = null;
        bool allowErrorResponse = true;
        bool hintBudgetStarted = false;
        ResponseDeadline deadline = default;
        HttpResponse.FileBody? file = null;
        bool chunked;
        try
        {
            HttpResponse response;
            var borrowed = app as BorrowedApplication;
            HttpRequest? request = borrowed == null
                ? new HttpRequest(head.Method, head.Target, head.Path, head.Authority, headers,
                    stage?.Retain() ?? default, endFields) { UpgradeProtocol = head.UpgradeProtocol }
                : null;
            if (borrowed != null)
            {
                // Session owns the input window and staging blocks through the final write.
                // Never expose this memory to a callback that can retain it.
                phase = ExchangeOutcome.HandlerTimeout;
                lifetime.CancelAfter(options.HandlerTimeout);
                response = borrowed.Handler(new BorrowedRequest(head, headers, stage?.Written ?? data, endFields)).Response;
                Keep(response);
            }
            else if (app is BufferedApplication buffered)
            {
                phase = ExchangeOutcome.HandlerTimeout;
                lifetime.CancelAfter(options.HandlerTimeout);
                var operation = buffered.Handler(request!, token);
                if (operation.IsCompletedSuccessfully) response = Keep(operation.Result);
                else
                {
                    var task = operation.AsTask();
                    // WaitAsync can finish before the handler. Publish the
                    // original task before cancellation can win that race.
                    PendingApplication = task;
                    response = Keep(await task.WaitAsync(token));
                    PendingApplication = null;
                }
            }
            else
            {
                var body = new HttpRequestBody(this) { Grant = options.ContinueOnRead && head.Continue };
                try
                {
                    var operation = ((StreamingApplication)app).Handler(request!, body, token);
                    if (operation.IsCompletedSuccessfully) response = Keep(operation.Result);
                    else
                    {
                        var task = operation.AsTask();
                        PendingApplication = task;
                        response = Keep(await task.WaitAsync(token));
                        PendingApplication = null;
                    }
                }
                finally
                {
                    await body.EndAsync(this, lifetime);
                    CheckBodyClock();
                }

                if (response.DuplexWriter != null)
                {
                    await body.GrantAsync(this); // Before the final head.
                    // Only the original streaming handler may transfer the cursor.
                    // Never make an old reader valid again, even during its own request.
                    if (head.Method is "HEAD" or "CONNECT" || !response.Body.IsEmpty ||
                        response.StatusCode is < 200 or > 599 or 204 or 205 or 304)
                        throw new InvalidDataException();
                    close |= draining.IsCancellationRequested;
                    bool offered = !legacyPeer && UseTrailers(BodyPlan.Content, head.Te, head.Willing, response.TrailerCount != 0);
                    headStart = SerializeEnvelope(response, close, BodyPlan.Content, chunked: !legacyPeer, offered);
                    allowErrorResponse = false;
                    Replying = !token.IsCancellationRequested;
                    await DuplexAsync(response, body, headStart, lifetime);
                    return !close;
                }
                bodyTimer = null;

                // RFC 9112 §9.3, CVE-2022-22720. Application return alone
                // cannot establish where the next request starts.
                close = CloseAfterRequest(close, body.IsComplete);
            }
            if (response.AfterHints != null)
            {
                // RFC 9110 §15.2 and RFC 9112 §9.2. Hints do not retire the
                // request. Count a preceding 100 against the same local limit.
                if (head.Method == "CONNECT") throw new InvalidDataException();
                phase = ExchangeOutcome.ResponseTimeout;
                deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);
                hintBudgetStarted = true;
                int remaining = options.MaxInterim - (head.Continue ? 1 : 0);
                while (response.AfterHints != null)
                {
                    if (remaining-- == 0) throw new InvalidDataException("Too many interim responses");
                    // RFC 9110 §15.2 forbids 1xx for HTTP/1.0. Only skip the
                    // wire step. Suppressed hints still spend one slot and
                    // the continuation shares the final write deadline (#113).
                    if (!legacyPeer)
                    {
                        SerializeHints(response);
                        // A partial write or failed flush has no known message
                        // boundary. Only a complete 103 permits another status.
                        allowErrorResponse = false;
                        await deadline.WriteAsync(transport, output.Written);
                        await transport.FlushAsync(token);
                        deadline.Check();
                        output.Reset();
                        allowErrorResponse = true;
                    }
                    var operation = response.AfterHints(token);
                    if (operation.IsCompletedSuccessfully) response = Keep(operation.Result);
                    else
                    {
                        var task = operation.AsTask();
                        PendingApplication = task;
                        response = Keep(await task.WaitAsync(token));
                        PendingApplication = null;
                    }
                    deadline.Check();
                }
                if (response.Handoff != null) throw new InvalidDataException();
            }
            if (response.DuplexWriter != null) throw new InvalidDataException();
            if (response.Handoff is { } handoff)
            {
                if (request == null) throw new InvalidDataException();
                PrepareHandoff(request, response, handoff, close);
                // Past this point even a failed flush may have transferred bytes.
                // A second HTTP status would corrupt the new protocol.
                allowErrorResponse = false;
                phase = ExchangeOutcome.HandoffTimeout;
                await RunHandoffAsync(handoff.Handler, lifetime);
                Settle(ExchangeOutcome.Completed);
                return false;
            }
            // RFC 9112 §6.3. A successful CONNECT needs a protocol owner.
            // Ordinary refusals end the connection, including any read-ahead.
            if (head.Method == "CONNECT")
            {
                if (response.StatusCode is >= 200 and < 300) throw new InvalidDataException();
                close = true;
            }
            // The borrowed handler has returned. An echo already holds its
            // own view. From here the same slot carries only response bytes.
            data = response.Body;
            if (response.GeneratesBody && !data.IsEmpty) throw new InvalidDataException();
            // A stream of unknown length cannot promise an empty representation.
            if (response.ContentLength is null && response.StatusCode is 204 or 205 or 304)
                throw new InvalidDataException();
            var plan = PlanResponse(response.StatusCode, response.ContentLength.GetValueOrDefault(), head.Method == "HEAD");
            if (plan == BodyPlan.Reject)
                throw new InvalidDataException();
            // An HTTP/1.0 client cannot read chunks or trailers. A stream of
            // unknown length ends when we close.
            bool trailers = !legacyPeer && UseTrailers(plan, head.Te, head.Willing, response.TrailerCount != 0);
            chunked = trailers || (!legacyPeer && plan == BodyPlan.Content && response.ContentLength is null);
            // RFC 9112 §9.6. Signal closure while the head is still ours.
            // Already committed streams finish under their original framing.
            close |= draining.IsCancellationRequested;
            headStart = SerializeEnvelope(response, close, plan, chunked, trailers);
            if (response.Producer != null)
            {
                if (plan == BodyPlan.Content) streaming = response;
                placement = BodyWrite.Omit;
            }
            else if (response.FileContent is { } content)
            {
                // The length is a promise once the head is out. HEAD makes it too.
                if (RandomAccess.GetLength(content.Handle) < content.Offset + response.ContentLength.GetValueOrDefault())
                    throw new InvalidDataException("The file is shorter than the response");
                placement = BodyWrite.Omit;
                if (plan == BodyPlan.Content && response.ContentLength > 0) file = content;
            }
            else if (response.GeneratesBody)
            {
                // RFC 9112 §6.3. Generate after the validated head (and chunk
                // size, if offered), before committing any bytes to the peer.
                if (plan == BodyPlan.Content) output.Generate(response);
                placement = BodyWrite.Combined;
            }
            else
            {
                placement = SelectWrite(plan, chunked, data.Length, output.Free);
                if (placement == BodyWrite.Combined) output.Append(data.Span);
            }
        }
        catch (Exception error) when (allowErrorResponse)
        {
            token.ThrowIfCancellationRequested();
            // A complete 103 still permits one final error, under the same clock.
            if (hintBudgetStarted) deadline.Check();
            else lifetime.CancelAfter(options.WriteTimeout);
            Settle(HandlerFailure(error));
            int status = error is HttpRequestBody.ReadFailure failure ? failure.Status : 500;
            await WriteError(status);
            if (hintBudgetStarted) deadline.Check();
            return false;
        }

        phase = ExchangeOutcome.ResponseTimeout;
        // A reply that is stopped before its first byte was never begun.
        token.ThrowIfCancellationRequested();
        Replying = true;
        if (!hintBudgetStarted) deadline = new ResponseDeadline(lifetime, options.WriteTimeout, clock);
        var last = headStart == 0 ? this : null;
        var only = streaming == null && file == null && placement != BodyWrite.Separate ? last : null;
        if (placement == BodyWrite.Separate && transport is WatchedStream both)
        {
            await deadline.WriteAsync(both, output.Written[headStart..], data, last);
            placement = BodyWrite.Omit;
        }
        else if (file != null && transport is WatchedStream before) await deadline.WriteBeforeFileAsync(before, output.Written[headStart..]);
        else await deadline.WriteAsync(transport, output.Written[headStart..], only);
        if (streaming != null)
        {
            // Only normal producer completion can authorize the staged zero chunk
            // or a successor. RFC 9112 §§7.1, 8 and 9.3.
            var body = new HttpResponseBody(transport, deadline, streaming.ContentLength, chunked);
            await body.ProduceAsync(streaming, this, lifetime);
        }
        if (file != null) await SendFileAsync(file, kept!.ContentLength.GetValueOrDefault(), deadline);
        if (placement == BodyWrite.Separate) await deadline.WriteAsync(transport, data, last);
        if (headStart != 0) await deadline.WriteAsync(transport, output.Written[..headStart], this);
        output.Reset();
        Replying = false;
        Settle(ExchangeOutcome.Completed);
        return !close;
    }

    // Set before the first byte of a final reply, until it is complete.
    internal bool Replying { get; private set; }

    // #436. A streaming reply ended in a write that the client had not taken.
    internal bool CutReply;

    // The last byte went out. The client may take its time with it.
    internal void HandedOver() => Replying = false;

    // The response of the current exchange. Session closes its file afterwards.
    HttpResponse? kept;

    HttpResponse Keep(HttpResponse response) => kept = response;

    void CloseReplyFile()
    {
        kept?.FileContent?.Close();
        kept = null;
        // A handler that missed its deadline can still open a file and return it.
        if (PendingApplication is Task<HttpResponse> late)
            _ = late.ContinueWith(static done => done.Result.FileContent?.Close(), CancellationToken.None,
                TaskContinuationOptions.OnlyOnRanToCompletion | TaskContinuationOptions.ExecuteSynchronously, TaskScheduler.Default);
    }

    // #417. The kernel sends what it can. The rest is copied, which also
    // names the error if the file or the connection has failed.
    async ValueTask SendFileAsync(HttpResponse.FileBody file, long left, ResponseDeadline deadline)
    {
        long at = file.Offset;
        if (transport is WatchedStream direct && !file.Handle.IsClosed)
        {
            int unsent = 0;
            while (left != 0 && unsent == 0)
            {
                int part = (int)Math.Min(left, 1 << 30);
                deadline.Check();
                unsent = await direct.SendFileAsync(file.Handle, at, part, token);
                if (left == part && unsent == 0) HandedOver();
                deadline.Check();
                at += part - unsent;
                left -= part - unsent;
            }
            if (left == 0) return;
        }
        byte[] block = ArrayPool<byte>.Shared.Rent((int)Math.Min(left, 64 << 10));
        try
        {
            while (left != 0)
            {
                int count;
                try { count = await RandomAccess.ReadAsync(file.Handle, block.AsMemory(0, (int)Math.Min(left, block.Length)), at, token); }
                catch (Exception error) when (error is not OperationCanceledException) { throw new ApplicationFailure("The file could not be read", error); }
                // RFC 9112 §8. Never fill the gap. The peer sees an incomplete response.
                if (count == 0) throw new ApplicationFailure("The file ended before the response");
                await deadline.WriteAsync(transport, block.AsMemory(0, count), left == count ? this : null);
                at += count;
                left -= count;
            }
        }
        finally { ArrayPool<byte>.Shared.Return(block); }
    }

    // RFC 9112 §§7.1, 8 and 9.3. After commitment an incomplete upload
    // leaves an incomplete response. Never append a second status or allow
    // the next request to consume an unread suffix (CVE-2022-22720).
    async Task DuplexAsync(HttpResponse response, HttpRequestBody previous, int headStart,
        CancellationTokenSource lifetime)
    {
        // Keep the earlier absolute deadline through both directions and the
        // last flush. The producer cannot buy a fresh upload budget, and the
        // rest of the upload earns no more time (#101).
        bodyFrozen = true;
        long start = clock.GetTimestamp();
        bool writeFirst = options.WriteTimeout < BodyLimit - clock.GetElapsedTime(bodyStart, start);
        var deadline = writeFirst
            ? new ResponseDeadline(token, start, options.WriteTimeout, clock)
            : new ResponseDeadline(token, bodyStart, BodyLimit, clock);
        if (writeFirst) lifetime.CancelAfter(options.WriteTimeout);

        try
        {
            await deadline.WriteAsync(transport, output.Written[headStart..]);
            await transport.FlushAsync(token);
            deadline.Check();
            var input = new HttpRequestBody(this, previous);
            var writer = new HttpResponseBody(transport, deadline, null, chunked: !legacyPeer);
            await writer.ProduceAsync(response, this, lifetime, input);
            if (!input.IsComplete) throw new ApplicationFailure("Duplex producer left request content unread");
            bodyTimer = null;
            await deadline.WriteAsync(transport, output.Written[..headStart], this);
            await transport.FlushAsync(token);
            deadline.Check();
        }
        catch
        {
            // CheckBodyClock needs the original phase until the producer
            // retires. Only then attribute timeout to the earlier deadline.
            if (writeFirst) phase = ExchangeOutcome.ResponseTimeout;
            throw;
        }
        output.Reset();
        Replying = false;
        Settle(ExchangeOutcome.Completed);
    }

    // RFC 8297 §2 permits repeated 103s. Our opt-in API sends only Link
    // fields, never framing, trailers, or fields from an earlier section.
    void SerializeHints(HttpResponse response)
    {
        if (response.StatusCode != 103 || !response.Body.IsEmpty || response.TrailerCount != 0 ||
            response.HeaderCount is 0 or > Limits.Fields) throw new InvalidDataException();
        output.Append("HTTP/1.1 103 Early Hints\r\n"u8);
        foreach (var (name, value) in response.Headers)
        {
            if (!string.Equals(name, "Link", StringComparison.OrdinalIgnoreCase) || string.IsNullOrWhiteSpace(value))
                throw new InvalidDataException();
            output.Field("Link", value, 0);
        }
        output.Append("\r\n"u8);
        if (output.Count > Limits.SectionBytes) throw new InvalidDataException();
    }

    enum BodyWrite : byte { Omit, Combined, Separate }

    static BodyWrite SelectWrite(BodyPlan plan, bool chunked, int size, int free)
    {
        if (plan != BodyPlan.Content || size == 0) return BodyWrite.Omit;
        return !chunked && size <= free ? BodyWrite.Combined : BodyWrite.Separate;
    }

    enum BodyPlan : byte { Reject, NoLength, LengthOnly, Content }

    // RFC 9110 §§8.6, 9.3.2. HEAD can advertise a representation without
    // sending it. A persistent 205 needs explicit framing (RFC 9112 §6.3).
    static BodyPlan PlanResponse(int status, long size, bool head)
    {
        if (status < 200 || status > 599)
            return BodyPlan.Reject;
        if (status == 204 || status == 304)
            return size == 0 ? BodyPlan.NoLength : BodyPlan.Reject;
        if (status == 205)
            return size == 0 ? BodyPlan.LengthOnly : BodyPlan.Reject;
        return head ? BodyPlan.LengthOnly : BodyPlan.Content;
    }

    // RFC 9110 §§5.4, 6.6.1 and 8.6. Reserve Date once and count
    // Content-Length even if it is zero or the request was HEAD.
    static int ResponseCapacity(bool close, bool length) =>
        Limits.Fields - 1 - (close ? 1 : 0) - (length ? 1 : 0);

    // RFC 9112 §5. Accepted strings are ASCII, so character counts equal
    // wire octets. Reserve the colon and space even when the value is empty.
    static bool FieldFits(int name, int value) =>
        name > 0 && name <= Limits.LineBytes - 2 && value <= Limits.LineBytes - 2 - name;

    // RFC 9110 §10.1.4 and RFC 9112 §§6.3, 7.4. The TE offer and its
    // Connection nomination are separate, and HEAD can never send chunks.
    static bool UseTrailers(BodyPlan plan, bool nominated, bool willing, bool supplied) =>
        plan == BodyPlan.Content && nominated && willing && supplied;

    static readonly HashSet<string> ReservedHeaders = new(StringComparer.OrdinalIgnoreCase)
    {
        "host", "expect", "content-length", "transfer-encoding", "connection", "trailer",
        "upgrade", "date", "keep-alive", "te", "proxy-connection"
    };

    // Outgoing text is HTAB or visible ASCII including space. Incoming
    // values have different octet rules and deliberately bypass this set.
    static readonly SearchValues<char> FieldText = CreateFieldText();

    static SearchValues<char> CreateFieldText()
    {
        Span<char> allowed = stackalloc char['~' - ' ' + 2];
        allowed[0] = '\t';
        for (char c = ' '; c <= '~'; c++) allowed[1 + c - ' '] = c;
        return SearchValues.Create(allowed);
    }

    static void ValidateField(string name, string value)
    {
        if (name is null || value is null || !FieldFits(name.Length, value.Length) ||
            name.AsSpan().ContainsAnyExcept(TokenChars) || value.AsSpan().ContainsAnyExcept(FieldText))
            throw new InvalidDataException();
    }

    // RFC 9110 §§5.3, 6.6.2. The byte-level declaration proof depends
    // on this exact append, including the absence of a leading comma.
    static void AppendDeclaredName(ref ResponseBuffer declaration, int start, string name)
    {
        if (declaration.Count > start) declaration.Append(", "u8);
        declaration.AsciiText(name);
    }

    // Keep the first spelling. Search the bounded prefix of hashes with
    // IndexOf, then compare actual names on every hit, including collisions.
    static bool DeclaredEarlier(List<HttpField> fields, Span<int> hashes, int index, string name)
    {
        if (fields.Count == 1) return false;
        int hash = StringComparer.OrdinalIgnoreCase.GetHashCode(name);
        hashes[index] = hash;
        int offset = 0;
        while (offset < index)
        {
            int match = hashes[offset..index].IndexOf(hash);
            if (match < 0) break;
            offset += match;
            if (Ascii.EqualsIgnoreCase(fields[offset].Name, name)) return true;
            offset++;
        }
        return false;
    }

    // RFC 9110 §§6.5.1, 6.6.2. Only the declaration folds duplicates.
    // Check omitted trailers against the same limits without encoding them.
    // What we send in a trailer, in a response or after an upload.
    static bool TrailerName(ReadOnlySpan<char> token) =>
        token.Length > 2 && Ascii.EqualsIgnoreCase(token[..2], "x-"u8) && !token[2..].ContainsAnyExcept(TokenChars) ||
        Ascii.EqualsIgnoreCase(token, "content-digest"u8) ||
        Ascii.EqualsIgnoreCase(token, "repr-digest"u8) ||
        Ascii.EqualsIgnoreCase(token, "server-timing"u8);

    void SerializeTrailers(List<HttpField> trailers, bool emit)
    {
        Span<int> hashes = stackalloc int[Limits.Fields];
        if (emit) output.Append("Trailer: "u8);
        int start = output.Count;
        int length = 0, sectionBytes = 2, index = 0;
        foreach (var (name, value) in trailers)
        {
            if (!emit)
            {
                ValidateField(name, value);
                sectionBytes += name.Length + value.Length + 4;
                if (sectionBytes > Limits.SectionBytes) throw new InvalidDataException();
            }
            ReadOnlySpan<char> token = name;
            // Validate the actual name being appended, even on the second
            // pass over the application's mutable fields.
            if (!TrailerName(token)) throw new InvalidDataException();
            if (DeclaredEarlier(trailers, hashes, index++, name)) continue;
            length += (length == 0 ? 0 : 2) + name.Length;
            if (!FieldFits("Trailer".Length, length)) throw new InvalidDataException();
            if (emit) AppendDeclaredName(ref output, start, name);
        }
        if (emit) output.Append("\r\n"u8);
    }

    // Stage the suffix first so both sections share one buffer even when
    // the body is sent directly from handler memory. Validate before writing.
    int SerializeEnvelope(HttpResponse response, bool close, BodyPlan plan, bool chunked, bool trailers)
    {
        long size = response.ContentLength.GetValueOrDefault();
        bool length = (plan == BodyPlan.Content && (chunked || response.ContentLength.HasValue || !legacyPeer))
            || (plan == BodyPlan.LengthOnly && response.ContentLength.HasValue);
        // RFC 9110 §7.8. A 426 must name the acceptable protocol, and a sender of
        // Upgrade must list it in Connection. The name is reserved, so only this
        // writer can add it. Without a protocol there is no valid 426 (#136).
        string? required = response.StatusCode == 426
            ? options.UpgradeProtocol ?? throw new InvalidDataException("426 without an upgrade protocol") : null;
        int slots = ResponseCapacity(close || required != null, length) - (trailers ? 1 : 0) - (required != null ? 1 : 0);
        if (response.HeaderCount > slots) throw new InvalidDataException();
        if (response.TrailerCount > Limits.Fields) throw new InvalidDataException();
        if (chunked)
        {
            // Each streaming write owns its own final CRLF. The buffered
            // path sends it as part of the suffix after the single chunk.
            output.Append(size == 0 || response.Producer != null ? "0\r\n"u8 : "\r\n0\r\n"u8);
            if (!trailers) output.Append("\r\n"u8);
        }
        if (trailers)
        {
            int suffix = output.Count;
            foreach (var (name, value) in response.Trailers)
                output.Field(name, value, suffix);
            output.Append("\r\n"u8);
            if (output.Count - suffix > Limits.SectionBytes) throw new InvalidDataException();
        }
        int start = output.Count;
        output.Start(response.StatusCode, close && required == null);
        if (required != null)
        {
            output.Append(close ? "Connection: close, Upgrade\r\n"u8 : "Connection: Upgrade\r\n"u8);
            output.Field("Upgrade", required, start);
        }
        if (response.HeaderCount != 0)
        {
            foreach (var (name, value) in response.Headers)
            {
                output.Field(name, value, start);
                if (ReservedHeaders.Contains(name)) throw new InvalidDataException();
            }
        }
        if (chunked)
        {
            output.Append("Transfer-Encoding: chunked\r\n"u8);
        }
        else if (length)
        {
            output.Append("Content-Length: "u8);
            output.Number(size);
            output.Append("\r\n"u8);
        }
        if (response.TrailerCount != 0) SerializeTrailers(response.Trailers, trailers);
        output.Append("\r\n"u8);
        if (output.Count - start > Limits.SectionBytes) throw new InvalidDataException();
        // RFC 9112 §7.1. Empty content begins at the staged terminal zero.
        if (chunked && size > 0 && response.Producer == null)
        {
            output.Number(size, 'x');
            output.Append("\r\n"u8);
        }
        return start;
    }
}
