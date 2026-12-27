using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using Http11;

namespace Http11
{
    public sealed partial class ClientConnection
    {
        /// <summary>Send a bounded batch of bodyless GET, HEAD or OPTIONS requests.
        /// Await each callback before reading the next response. On error the
        /// completed prefix remains valid. Unanswered requests are never replayed.</summary>
        public async ValueTask PipelineAsync(IReadOnlyList<ClientRequest> requests,
            Func<ClientResponse, CancellationToken, ValueTask> deliver, CancellationToken cancellationToken = default)
        {
            ArgumentNullException.ThrowIfNull(requests);
            ArgumentNullException.ThrowIfNull(deliver);
            if (Interlocked.CompareExchange(ref state, Busy, Ready) != Ready)
                throw new InvalidOperationException("Connection is busy or closed");
            bool reusable = true;
            try
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
                timeout.CancelAfter(options.ExchangeTimeout);
                using var wire = new Wire(transport, timeout.Token);
                int count = requests.Count;
                if (count <= 0 || count > options.MaxPipelineRequests || count > Limits.SectionBytes)
                    throw new ArgumentOutOfRangeException(nameof(requests));
                // Snapshot the method with its serialized head. The caller may
                // change the list during an awaited callback (RFC 9112 §9.2).
                var methods = new string[count];
                var observers = new Func<ClientInterim, CancellationToken, ValueTask>?[count];
                bool closing = false;
                for (int i = 0; i < count; i++)
                {
                    var request = requests[i];
                    if (request?.Method is not ("GET" or "HEAD" or "OPTIONS") || request.Upload != null)
                        throw new InvalidDataException("Expected a bodyless GET, HEAD or OPTIONS request");
                    // RFC 9112 §9.6. Nothing may follow a request that says close.
                    if (request.Close && i + 1 < count)
                        throw new InvalidDataException("Only the last request of a pipeline can close the connection");
                    closing = request.Close;
                    wire.PrepareRequest(authority, request, 0);
                    methods[i] = request.Method;
                    observers[i] = request.OnInterim;
                }
                timeout.Token.ThrowIfCancellationRequested();
                reusable = false;
                CheckUnread();
                reusable = await wire.PipelineAsync(methods, observers, options.MaxInterim, deliver) && !closing;
            }
            catch (Wire.Rejection ex)
            {
                throw new InvalidDataException("Response exceeds the configured limits", ex);
            }
            finally
            {
                if (reusable) Interlocked.CompareExchange(ref state, Ready, Busy);
                else await RetireAsync();
            }
        }
    }
}

sealed partial class Wire
{
    // RFC 9112 §§9.2–9.3.2. Only the last final can release the reader.
    const byte Retire = 0, ReadyForSend = 1, Advance = 2, ShortBatch = 3;

    static byte PipelineAction(bool closing, bool more, bool buffered)
    {
        if (more) return closing ? ShortBatch : Advance;
        return closing || buffered ? Retire : ReadyForSend;
    }

    internal async ValueTask<bool> PipelineAsync(string[] methods,
        Func<ClientInterim, CancellationToken, ValueTask>?[] observers, int maxInterim,
        Func<ClientResponse, CancellationToken, ValueTask> deliver)
    {
        await transport.WriteAsync(output.Written, token);
        // A stream can complete an in-flight operation successfully after
        // cancellation. Do not start another operation on that completion.
        token.ThrowIfCancellationRequested();
        await transport.FlushAsync(token);
        token.ThrowIfCancellationRequested();
        for (int i = 0; i < methods.Length; i++)
        {
            // Head clears the field collection on each interim. Give every
            // final its own collection so a callback can retain its response.
            responseFields = [];
            observer = observers[i];
            var (status, mode, size, close) = await ReadFinalHeadAsync(methods[i], maxInterim);
            var response = await CompleteClientReplyAsync(status, mode, size);
            await deliver(response, token);
            token.ThrowIfCancellationRequested();
            switch (PipelineAction(close, i + 1 < methods.Length, pos != end))
            {
                case Advance: continue;
                case ShortBatch: throw new EndOfStreamException("Connection closed with unanswered requests");
                case ReadyForSend: return true;
                default: return false;
            }
        }
        throw new InvalidOperationException();
    }
}
