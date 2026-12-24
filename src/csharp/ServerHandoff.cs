using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Http11;

namespace Http11
{
    /// <summary>Use the channel until the callback completes. Await each operation in its direction.</summary>
    public delegate ValueTask ServerHandoffHandler(ServerHandoff channel, CancellationToken cancellationToken);

    /// <summary>Borrowed duplex access to a switched connection. The HTTP server retains the transport lease.</summary>
    public sealed class ServerHandoff
    {
        readonly Lock gate = new();
        readonly CancellationToken cancellation;
        Stream? transport;
        ReadOnlyMemory<byte> prefix;
        bool reading, writing, broken;
        TaskCompletionSource? pending;

        internal ServerHandoff(Stream transport, ReadOnlyMemory<byte> prefix, CancellationToken cancellation)
        {
            this.transport = transport;
            this.prefix = prefix;
            this.cancellation = cancellation;
        }

        Stream Begin(bool read)
        {
            lock (gate)
            {
                var stream = transport ?? throw new ObjectDisposedException(nameof(ServerHandoff));
                cancellation.ThrowIfCancellationRequested();
                ref bool busy = ref (read ? ref reading : ref writing);
                if (busy) throw new InvalidOperationException("Overlapping operations in one direction");
                busy = true;
                return stream;
            }
        }

        internal bool Broken { get { lock (gate) return broken; } }

        void Finish(bool read, bool success)
        {
            lock (gate)
            {
                if (!success) broken = true;
                if (read) reading = false;
                else writing = false;
                if (!reading && !writing) pending?.TrySetResult();
            }
        }

        /// <summary>Return unread protocol bytes before reading the underlying stream.</summary>
        public async ValueTask<int> ReadAsync(Memory<byte> destination)
        {
            var source = Begin(true);
            bool success = false;
            try
            {
                int count = 0;
                if (!destination.IsEmpty && prefix.IsEmpty) count = await source.ReadAsync(destination, cancellation);
                else if (!destination.IsEmpty)
                {
                    count = Math.Min(destination.Length, prefix.Length);
                    prefix[..count].CopyTo(destination);
                    prefix = prefix[count..];
                }
                success = true;
                return count;
            }
            finally { Finish(true, success); }
        }

        /// <summary>Write protocol bytes without HTTP framing.</summary>
        public async ValueTask WriteAsync(ReadOnlyMemory<byte> data)
        {
            var destination = Begin(false);
            bool success = false;
            try
            {
                await destination.WriteAsync(data, cancellation);
                success = true;
            }
            finally { Finish(false, success); }
        }

        public async ValueTask FlushAsync()
        {
            var destination = Begin(false);
            bool success = false;
            try
            {
                await destination.FlushAsync(cancellation);
                success = true;
            }
            finally { Finish(false, success); }
        }

        internal async ValueTask RevokeAsync(CancellationTokenSource lifetime)
        {
            Task? drain = null;
            lock (gate)
            {
                transport = null;
                if (reading || writing)
                {
                    pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
                    drain = pending.Task;
                }
            }
            // No new operations can start. Wait for old ones before Wire
            // returns the prefix to its pool or the listener begins teardown.
            if (drain != null)
            {
                bool expired = lifetime.IsCancellationRequested;
                try { await lifetime.CancelAsync(); }
                catch (AggregateException error) { throw new IOException("Protocol cancellation failed", error); }
                finally
                {
                    await drain;
                    prefix = default;
                }
                const string message = "Protocol callback returned with pending I/O";
                throw expired ? new IOException(message) : new ApplicationFailure(message);
            }
            prefix = default;
        }
    }
}

sealed partial class Wire
{
    internal static void ValidateHandoffOptions(ServerOptions settings)
    {
        if (settings.TunnelAuthority is { } authority &&
            (authority.Length > Limits.LineBytes - "CONNECT  HTTP/1.1".Length || !Host(authority, requirePort: true)))
            throw new ArgumentException("Expected a CONNECT destination with port", nameof(settings.TunnelAuthority));
        if (settings.UpgradeProtocol is not { } protocol) return;
        int slash = protocol.IndexOf('/');
        if (protocol.Length > Limits.LineBytes - "Upgrade: ".Length || slash == 0 || slash == protocol.Length - 1)
            throw new ArgumentException("Expected one protocol", nameof(settings.UpgradeProtocol));
        for (int i = 0; i < protocol.Length; i++)
            if (i != slash && !Token(protocol[i]))
                throw new ArgumentException("Expected one protocol", nameof(settings.UpgradeProtocol));
    }

    // RFC 9110 §§7.8, 9.3.6. An offer requires membership, not the client's
    // exact single-layer response rule. See spec/HANDOFF.md and CVE-2024-23326.
    // Local policy restricts switching to bodyless requests without Expect.
    static bool HandoffAllowed(bool connect, bool get, bool close, bool expect, bool payload,
        bool authorityMatches, bool nominated, bool offered) =>
        !close && !expect && !payload && (connect ? authorityMatches : get && nominated && offered);

    void PrepareHandoff(HttpRequest request, HttpResponse response, HttpResponse.Switch handoff)
    {
        if (draining.IsCancellationRequested || handoff.Tunnel != (request.Method == "CONNECT") ||
            response.StatusCode != (handoff.Tunnel ? 200 : 101) ||
            (!handoff.Tunnel && request.UpgradeProtocol == null) ||
            !response.Body.IsEmpty || response.Trailers.Count != 0)
            throw new InvalidDataException("Ineligible protocol switch");

        int slots = Limits.Fields - (handoff.Tunnel ? 1 : 2);
        if (response.Headers.Count > slots) throw new InvalidDataException();
        if (handoff.Tunnel) output.Start(200, false);
        else
        {
            output.Append("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n"u8);
            output.Field("Upgrade", request.UpgradeProtocol!, 0);
        }
        foreach (var (name, value) in response.Headers)
        {
            if (ReservedHeaders.Contains(name)) throw new InvalidDataException();
            output.Field(name, value, 0);
        }
        if (output.Count > Limits.SectionBytes - 2) throw new InvalidDataException();
        output.Append("\r\n"u8);
    }

    async Task RunHandoffAsync(ServerHandoffHandler handler, CancellationTokenSource lifetime)
    {
        token.ThrowIfCancellationRequested();
        await transport.WriteAsync(output.Written, token);
        token.ThrowIfCancellationRequested();
        await transport.FlushAsync(token);
        token.ThrowIfCancellationRequested();
        // Keep the original pooled window leased until all opaque I/O ends.
        var channel = new ServerHandoff(transport, input.AsMemory(pos, end - pos), token);
        try
        {
            var operation = handler(channel, token);
            if (operation.IsCompletedSuccessfully) operation.GetAwaiter().GetResult();
            else await operation.AsTask().WaitAsync(token);
            token.ThrowIfCancellationRequested();
        }
        catch (Exception error) when (error is not OperationCanceledException && !(error is IOException && channel.Broken))
        {
            const string message = "Protocol callback failed after switching";
            throw token.IsCancellationRequested ? new IOException(message, error) : new ApplicationFailure(message, error);
        }
        finally { await channel.RevokeAsync(lifetime); }
    }
}
