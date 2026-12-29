using System;
using System.IO;
using System.Net.Sockets;
using System.Threading;

namespace Http11;

/// <summary>Why a request of a <see cref="ClientPool"/> has no reply.</summary>
public enum ClientFailureReason
{
    /// <summary>The client does not send such a request. Another try ends the same way.</summary>
    Refused,
    /// <summary>No connection became free in time.</summary>
    PoolFull,
    /// <summary>The pool was closed first.</summary>
    PoolClosed,
    /// <summary>No connection could be opened.</summary>
    Unopened,
    /// <summary>The time for the exchange passed.</summary>
    TimedOut,
    /// <summary>The caller gave up.</summary>
    Canceled,
    /// <summary>The peer ended or reset the connection before its reply was complete.</summary>
    Ended,
    /// <summary>The reply breaks the protocol or exceeds a limit of this client.</summary>
    BadReply,
    /// <summary>The caller's own source, destination or callback failed.</summary>
    Local,
}

/// <summary>Implemented by every exception that ends a request of a <see cref="ClientPool"/>.</summary>
public interface IClientFailure
{
    ClientFailureReason Reason { get; }
    /// <summary>False only if no byte of the request was offered to a connection, so that another
    /// try cannot repeat it. See spec/CLIENT-POOL.md.</summary>
    bool MayHaveBeenSent { get; }
}

public class ClientException : IOException, IClientFailure
{
    public ClientFailureReason Reason { get; }
    public bool MayHaveBeenSent { get; }

    internal ClientException(ClientFailureReason reason, bool sent, Exception? inner, string? message = null) :
        base(message ?? Describe(reason, sent), inner) => (Reason, MayHaveBeenSent) = (reason, sent);

    internal static string Describe(ClientFailureReason reason, bool sent) => reason switch
    {
        ClientFailureReason.Refused => "The client does not send this request",
        ClientFailureReason.Unopened => "No connection could be opened",
        ClientFailureReason.TimedOut => "The exchange took too long",
        ClientFailureReason.Canceled => "The caller gave up",
        ClientFailureReason.Ended => "The connection ended before the reply was complete",
        ClientFailureReason.BadReply => "The reply breaks the protocol or exceeds a limit",
        _ => "The caller's source, destination or callback failed"
    } + (sent ? ". The peer may have acted on the request" : ". The request was not sent");
}

/// <summary>Every connection stayed in use for the whole wait. Nothing of the request was sent.</summary>
public sealed class ClientPoolFullException() : ClientException(ClientFailureReason.PoolFull, false, null,
    "No connection became free in time. The request was not sent");

/// <summary>The pool was closed before the request had a connection. Nothing of it was sent.</summary>
public sealed class ClientPoolClosedException() :
    ObjectDisposedException(nameof(ClientPool), "The pool is closed. The request was not sent"), IClientFailure
{
    public ClientFailureReason Reason => ClientFailureReason.PoolClosed;
    public bool MayHaveBeenSent => false;
}

/// <summary>The caller's token ended the request.</summary>
public sealed class ClientCanceledException : OperationCanceledException, IClientFailure
{
    public ClientFailureReason Reason => ClientFailureReason.Canceled;
    public bool MayHaveBeenSent { get; }

    internal ClientCanceledException(bool sent, Exception? inner, CancellationToken token) :
        base(ClientException.Describe(ClientFailureReason.Canceled, sent), inner, token) => MayHaveBeenSent = sent;
}
