using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;

namespace Http11
{
    /// <summary>Why one exchange ended. An idle connection has no exchange.</summary>
    public enum ExchangeOutcome
    {
        /// <summary>The response or protocol callback finished, whatever status the handler chose.</summary>
        Completed,
        /// <summary>The server refused the request, including one truncated by the peer.</summary>
        Rejected,
        /// <summary>No capacity for in-flight work or buffered request bytes. The server sent 503.</summary>
        Overloaded,
        /// <summary>A handler, response producer or protocol callback failed or broke its contract.</summary>
        ApplicationFailed,
        /// <summary>The connection failed for a reason other than a deadline.</summary>
        TransportFailed,
        /// <summary>The host stopped the exchange.</summary>
        Cancelled,
        HeaderTimeout,
        BodyTimeout,
        HandlerTimeout,
        ResponseTimeout,
        HandoffTimeout
    }

    /// <summary>How one listener invocation ended, independent of the requests it served.</summary>
    public enum ListenerOutcome
    {
        /// <summary>Graceful shutdown returned Drained, including a stop before startup.</summary>
        Drained,
        /// <summary>Graceful shutdown returned TimedOut.</summary>
        TimedOut,
        /// <summary>The host cancelled an immediate-stop listener.</summary>
        Cancelled,
        /// <summary>The listener failed, including during startup or cleanup.</summary>
        Failed
    }

    /// <summary>Counts of finished exchanges and listeners. Safe to read while serving and to share
    /// between listeners. Holds no request content.</summary>
    public sealed class ServerMetrics
    {
        readonly long[] counts = new long[(int)ExchangeOutcome.HandoffTimeout + 1];
        readonly long[] listeners = new long[(int)ListenerOutcome.Failed + 1];

        /// <summary>Counts one result per listener task. Serving a single stream has no listener.</summary>
        public long ListenerCount(ListenerOutcome outcome) => Volatile.Read(ref listeners[(int)outcome]);

        internal void Add(ListenerOutcome outcome) => Interlocked.Increment(ref listeners[(int)outcome]);

        // #10. Observe the outer task. A handover runs a graceful stop inside it,
        // and disposing its timer can still fail after the workers have joined.
        internal async Task<ShutdownResult> ObserveAsync(Task<ShutdownResult> listener)
        {
            ShutdownResult result;
            try { result = await listener.ConfigureAwait(false); }
            catch
            {
                Add(ListenerOutcome.Failed);
                throw;
            }
            Add(result == ShutdownResult.Drained ? ListenerOutcome.Drained : ListenerOutcome.TimedOut);
            return result;
        }

        public long this[ExchangeOutcome outcome] => Volatile.Read(ref counts[(int)outcome]);

        internal void Add(ExchangeOutcome outcome) => Interlocked.Increment(ref counts[(int)outcome]);
    }

    // The application caused this failure after the response was committed.
    internal sealed class ApplicationFailure(string message, Exception? cause = null) : IOException(message, cause);
}

sealed partial class Wire
{
    // The deadline that owns the current wait. Only read when an exchange fails.
    Http11.ExchangeOutcome phase = Http11.ExchangeOutcome.HeaderTimeout;
    // Set by the first byte of a request and cleared by its first outcome, so
    // a failure while sending an error response cannot count twice.
    bool active;

    // Input can start an exchange only while the server waits for a head. A
    // read that finishes after an exchange failed must not start another one.
    void Arrive()
    {
        if (phase == Http11.ExchangeOutcome.HeaderTimeout) active = true;
    }

    internal void Settle(Http11.ExchangeOutcome outcome)
    {
        if (!active) return;
        active = false;
        if (outcome == Http11.ExchangeOutcome.Completed) phase = Http11.ExchangeOutcome.HeaderTimeout;
        options.Metrics?.Add(outcome);
    }

    static Http11.ExchangeOutcome HandlerFailure(Exception error) => error switch
    {
        Http11.HttpRequestBody.ReadFailure { Status: 500 } => Http11.ExchangeOutcome.TransportFailed,
        Http11.HttpRequestBody.ReadFailure => Http11.ExchangeOutcome.Rejected,
        _ => Http11.ExchangeOutcome.ApplicationFailed
    };

    // Only for committed callbacks with no earlier transport error. Observe
    // the cause before retiring pending I/O. Revocation can cancel the same
    // token or throw, and the host can stop while we wait for a buffer lease.
    CancellationToken hostCancellation;
    Http11.ExchangeOutcome? callbackOutcome;

    internal IOException CallbackFailure(Http11.ResponseDeadline deadline, string message, Exception error)
    {
        bool stopped = hostCancellation.IsCancellationRequested;
        bool interrupted = deadline.Token.IsCancellationRequested;
        callbackOutcome = stopped ? Http11.ExchangeOutcome.Cancelled
            : interrupted || deadline.Expired ? phase
            : Http11.ExchangeOutcome.ApplicationFailed;
        // Keep the original exception marker when the timer has yet to fire.
        // The listener uses it for teardown independently of the metric (#53).
        return interrupted ? new IOException(message, error) : new Http11.ApplicationFailure(message, error);
    }

    // A stop wakes a partial head by cancelling its timer.
    Http11.ExchangeOutcome StoppedOutcome(Exception error, bool aborted)
    {
        if (callbackOutcome is { } cause) return cause;
        if (error is Http11.HttpRequestBody.ReadFailure) return HandlerFailure(error);
        if (error is Http11.ApplicationFailure) return Http11.ExchangeOutcome.ApplicationFailed;
        if (aborted ||
            (draining.IsCancellationRequested && phase == Http11.ExchangeOutcome.HeaderTimeout))
            return Http11.ExchangeOutcome.Cancelled;
        // The write deadline can also elapse before its timer runs.
        if (token.IsCancellationRequested ||
            error is OperationCanceledException canceled && canceled.CancellationToken == token) return phase;
        return error is OperationCanceledException
            ? Http11.ExchangeOutcome.ApplicationFailed : Http11.ExchangeOutcome.TransportFailed;
    }
}
