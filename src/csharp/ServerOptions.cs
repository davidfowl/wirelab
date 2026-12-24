using System;
using System.Net;

namespace Http11;

public sealed record ServerOptions
{
    public IPAddress Address { get; init; } = IPAddress.Loopback;
    public int Port { get; init; } = 8080;
    /// Each slot awaits accept or serves one connection asynchronously.
    public int MaxConnections { get; init; } = 128;
    // Preserve the original option for callers that set an explicit bound.
    public int Workers { get => MaxConnections; init => MaxConnections = value; }
    public int Backlog { get; init; } = 128;
    public TimeSpan HeaderTimeout { get; init; } = TimeSpan.FromSeconds(10);
    public TimeSpan BodyTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan HandlerTimeout { get; init; } = TimeSpan.FromSeconds(30);
    /// One budget from the first final response write through the last,
    /// including time spent producing streamed content and trailers.
    public TimeSpan WriteTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan AcceptRetryDelay { get; init; } = TimeSpan.FromMilliseconds(100);
    /// <summary>Exact CONNECT destination including port. Null disables CONNECT.</summary>
    public string? TunnelAuthority { get; init; }
    /// <summary>One supported protocol name with optional version. Null disables Upgrade.</summary>
    public string? UpgradeProtocol { get; init; }
    /// <summary>Total budget for writing the switching head and running the protocol callback.</summary>
    public TimeSpan HandoffTimeout { get; init; } = TimeSpan.FromSeconds(5);
    /// One deadline across all connections after a graceful stop.
    public TimeSpan ShutdownTimeout { get; init; } = TimeSpan.FromSeconds(30);
    /// Per-connection wait for late peer bytes after sending FIN.
    public TimeSpan DrainTimeout { get; init; } = TimeSpan.FromMilliseconds(100);
    public int MaxBodyBytes { get; init; } = Limits.BodyBytes;
    /// Listener-wide limit on reserved decoded request bytes.
    public long MaxBufferedBodyBytes { get; init; } = 128L * 1024 * 1024;
    public int MaxRequests { get; init; } = Limits.Requests;

    /// <summary>Counts how exchanges end. Null records nothing.</summary>
    public ServerMetrics? Metrics { get; init; }

    static void ValidateTimeout(TimeSpan timeout, [System.Runtime.CompilerServices.CallerArgumentExpression(nameof(timeout))] string? name = null)
    {
        if (timeout.TotalMilliseconds is < 1 or > int.MaxValue) throw new ArgumentOutOfRangeException(name);
    }

    internal void Validate()
    {
        ArgumentNullException.ThrowIfNull(Address);
        if (Port is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(Port));
        if (MaxConnections is < 1 or > 1024) throw new ArgumentOutOfRangeException(nameof(MaxConnections));
        if (Backlog < 1) throw new ArgumentOutOfRangeException(nameof(Backlog));
        if (MaxBodyBytes is < 0 or > Limits.BodyBytes) throw new ArgumentOutOfRangeException(nameof(MaxBodyBytes));
        if (MaxBufferedBodyBytes < MaxBodyBytes) throw new ArgumentOutOfRangeException(nameof(MaxBufferedBodyBytes));
        if (MaxRequests is < 1 or > Limits.Requests) throw new ArgumentOutOfRangeException(nameof(MaxRequests));
        ValidateTimeout(HeaderTimeout);
        ValidateTimeout(BodyTimeout);
        ValidateTimeout(HandlerTimeout);
        ValidateTimeout(WriteTimeout);
        ValidateTimeout(ShutdownTimeout);
        ValidateTimeout(DrainTimeout);
        ValidateTimeout(HandoffTimeout);
        Wire.ValidateHandoffOptions(this);
        ValidateTimeout(AcceptRetryDelay);
    }
}

// Shared parser ceilings. Changing these requires reviewing the proof bounds.
internal static class Limits
{
    internal const int Requests = 100;
    internal const int Fields = 100;
    internal const int SectionBytes = 64 * 1024;
    internal const int ReadBufferBytes = 8 * 1024;
    internal const int LineBytes = 8 * 1024;
    internal const int ChunkOverhead = 1024 * 1024;
    internal const int BodyBytes = 16 * 1024 * 1024;
    internal const int DrainReads = 8;
}
