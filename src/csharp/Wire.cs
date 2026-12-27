using System;
using System.Buffers;
using System.IO;
using System.Net.Sockets;
using System.Runtime.CompilerServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

// One instance owns the unread bytes on a connection. Stop at the first
// complete line so the next parser can consume any buffered suffix.
sealed partial class Wire(Stream transport, CancellationToken token,
    Http11.ServerOptions settings, CancellationToken stopping) : IDisposable
{
    // Keep the default token construction out of the compiled dispatch loop.
    private static readonly Http11.ServerOptions ClientDefaults = new();
    internal Wire(Stream transport, CancellationToken token) : this(transport, token, ClientDefaults, default) { }

    const int Limit = Http11.Limits.BodyBytes;
    // Every deadline on this connection reads time here.
    readonly TimeProvider clock = settings.TimeProvider;
    // Only the connection owns these buffers. Retainable bodies must
    // survive independently, even if an asynchronous handler is cancelled.
    byte[] input = [];
    byte[]? splitLine;
    // The last line failed only for its length. splitLine holds the bytes before the limit.
    bool lineOverflow;
    // Rent only when issuing a positive-size read. A cancelled idle wait
    // needs no lease unless the retiring reader finds bytes queued (#157).
    Memory<byte> ReadWindow
    {
        get
        {
            if (input.Length == 0) input = ArrayPool<byte>.Shared.Rent(Http11.Limits.ReadBufferBytes);
            return input.AsMemory(0, Http11.Limits.ReadBufferBytes);
        }
    }

    public void Dispose() => ReleaseBuffers();

    void ReleaseBuffers()
    {
        if (input.Length != 0)
        {
            ArrayPool<byte>.Shared.Return(input, clearArray: true);
            input = [];
        }
        if (splitLine != null)
        {
            ArrayPool<byte>.Shared.Return(splitLine, clearArray: true);
            splitLine = null;
        }
        output.Dispose();
    }

    int pos, end;
    IdleSlots.Slot? idleSlot;

    // Every internal read has one awaiter.
    async ValueTask Fill()
    {
        if (pos < end)
        {
            Arrive();
            return;
        }
        // A partial read can finish after cancellation on a custom stream.
        // Do not start a second read for the rest of the line.
        token.ThrowIfCancellationRequested();
        pos = 0;
        // Only a connection between requests may be closed for another client.
        var waiting = !active && phase == Http11.ExchangeOutcome.HeaderTimeout ? idleSlot : null;
        var readToken = waiting?.Wait(token) ?? token;
        try
        {
            // RFC 9112 §9.3, #296. No pipelined suffix remains and the last
            // response write has finished. An empty read signals readiness,
            // never EOF. Keep the leases if the next request is already here.
            if (waiting is not null && transport is NetworkStream or WatchedStream)
            {
                var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);
                if (!ready.IsCompleted) ReleaseBuffers();
                await ready;
            }
            end = await (late is not null && input.Length == 0
                ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));
        }
        catch (OperationCanceledException) when (waiting is not null &&
            readToken.IsCancellationRequested && !token.IsCancellationRequested)
        {
            // RFC 9112 §9.5, #151 and #157. Input can arrive after the
            // watcher selects this peer. The cancelled receive has finished
            // and this worker is the only reader. Give queued bytes one read
            // under the original head deadline, never the retired token.
            // Keep Retiring until release even if the socket check or
            // receive throws (#145). Only a positive read resumes the slot.
            var retiring = waiting;
            waiting = null;
            end = 0;
            if (transport is NetworkStream { DataAvailable: true } or WatchedStream { DataAvailable: true })
                end = await transport.ReadAsync(ReadWindow, token);
            if (end == 0)
                retiring.EndIdleRead();
            else
                waiting = retiring;
        }
        finally
        {
            waiting?.Resume();
            if (late is not null) TakeLate();
        }
        if (end == 0) throw new EndOfStreamException();
        Arrive();
    }

    // Status lines still consume text. Fields and chunk sizes borrow bytes
    // through the next synchronous parse, never across a refill.
    async ValueTask<string> Line() => Encoding.Latin1.GetString((await LineBytes()).Span);

    ValueTask<ReadOnlyMemory<byte>> LineBytes() => ReadLineBytes(Http11.Limits.LineBytes);

    // Derive the search set from the same checked table as the split reader.
    // This includes forbidden controls, not just the two line terminators.
    static readonly SearchValues<byte> LineStops = CreateLineStops();

    static SearchValues<byte> CreateLineStops()
    {
        Span<byte> stops = stackalloc byte[256];
        int count = 0;
        for (int i = 0; i < stops.Length; i++)
            if (LineTable.Step(i, 0) != 1) stops[count++] = (byte)i;
        return SearchValues.Create(stops[..count]);
    }

    // Return the first stop even on a miss. A split line can copy the
    // checked prefix without scanning it again. See BufferedLine.lean.
    static int BufferedLength(ReadOnlySpan<byte> available, int cap, out int stop)
    {
        int n = available.IndexOfAny(LineStops);
        stop = n;
        return n >= 0 && n <= cap && n + 1 < available.Length &&
            LineTable.Step(available[n], 0) == 2 && LineTable.Step(available[n + 1], 1) == 3
            ? n : -1;
    }

    // RFC 9112 §2.2 permits bare LF in heads. Kestrel tests both modes. We
    // require CRLF everywhere so field boundaries agree with the strict chunk
    // reader (§7.1). See CVE-2022-35256 and CVE-2025-22871 in evidence/LINES.md.
    ValueTask<ReadOnlyMemory<byte>> ReadLineBytes(int cap)
    {
        int stop = -1;
        if (pos < end && TryBufferedLine(cap, out stop, out var line)) return new(line);
        return ReadMore(cap, stop);
    }

    bool TryBufferedLine(int cap, out int stop, out ReadOnlyMemory<byte> line)
    {
        int length = BufferedLength(input.AsSpan(pos, end - pos), cap, out stop);
        if (length < 0)
        {
            line = default;
            return false;
        }
        line = input.AsMemory(pos, length);
        pos += length + 2;
        return true;
    }

    async ValueTask<ReadOnlyMemory<byte>> ReadMore(int cap, int stop)
    {
        if (pos == end)
        {
            await Fill();
            if (TryBufferedLine(cap, out stop, out var line)) return line;
        }

        int count = 0;
        int afterCR = 0;
        while (true)
        {
            if (pos == end)
            {
                await Fill();
                // After CR the very next byte decides the line. A one-byte
                // refill also goes directly through the table.
                stop = afterCR != 0 || end - pos == 1
                    ? 0 : input.AsSpan(pos, end - pos).IndexOfAny(LineStops);
            }

            // Copy only the run already known to be content. At the cap,
            // leave the first excess byte to the ordinary rejection rule.
            if (stop != 0 && count < cap)
            {
                int run = Math.Min(stop < 0 ? end - pos : stop, cap - count);
                splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                input.AsSpan(pos, run).CopyTo(splitLine.AsSpan(count));
                count += run;
                pos += run;
                if (pos == end) continue;
            }
            byte b = input[pos++];
            switch (LineTable.Step(b, afterCR))
            {
                case 1 when count < cap:
                    splitLine ??= ArrayPool<byte>.Shared.Rent(Http11.Limits.LineBytes);
                    splitLine[count++] = b;
                    break;
                case 2: afterCR = 1; stop = 0; break;
                case 3: return count == 0 ? default : splitLine!.AsMemory(0, count);
                case 1: lineOverflow = true; goto default;
                default: throw new InvalidDataException("Invalid HTTP line");
            }
        }
    }

    internal ValueTask WriteBytes(ReadOnlyMemory<byte> data) => transport.WriteAsync(data, token);

    internal async ValueTask Write(string s)
    {
        // A duplex upload can outlive the response reader. The write owns
        // this lease until the stream completes, even on cancellation.
        byte[] bytes = ArrayPool<byte>.Shared.Rent(Encoding.UTF8.GetByteCount(s));
        try
        {
            int count = Encoding.UTF8.GetBytes(s, bytes);
            await transport.WriteAsync(bytes.AsMemory(0, count), token);
        }
        finally { ArrayPool<byte>.Shared.Return(bytes, clearArray: true); }
    }
}
