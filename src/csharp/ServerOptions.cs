using System;
using System.Collections.Immutable;
using System.IO;
using System.Net;

namespace Http11;

public sealed record ServerOptions
{
    static readonly ImmutableArray<string> DefaultUpgradeMethods = ["GET"];

    /// Bind settings (Address, Port and Backlog) are ignored for a host-supplied listener.
    public IPAddress Address { get; init; } = IPAddress.Loopback;
    public int Port { get; init; } = 8080;
    /// Each slot awaits accept or serves one connection asynchronously.
    /// Choose 1 through 16,384 within the host's socket and memory limits.
    /// On Linux a listener refuses to start if the process may not open that many files.
    public int MaxConnections { get; init; } = 128;
    /// <summary>Optional shared capacity. Each listener reserves MaxConnections
    /// until its slots finish. Each ServeConnectionAsync call reserves one.
    /// Insufficient capacity faults the task with ConnectionBudgetExceededException.</summary>
    public ConnectionBudget? ConnectionBudget { get; init; }
    /// <summary>Optional shared limit on requests through the final write and
    /// application task completion. Refuses excess work with 503 before Continue.
    /// Independent of the lifetime of the connection and buffered body size.</summary>
    public RequestConcurrencyBudget? RequestConcurrency { get; init; }
    /// <summary>Maximum live TCP connections per IPv4 address or IPv6 /64 on
    /// this listener. Zero disables the limit. Proxies share their own address.
    /// For ServeConnectionAsync the host owns admission.</summary>
    public int MaxConnectionsPerAddress { get; init; }
    // Preserve the original option for callers that set an explicit bound.
    public int Workers { get => MaxConnections; init => MaxConnections = value; }
    public int Backlog { get; init; } = 128;
    public TimeSpan HeaderTimeout { get; init; } = TimeSpan.FromSeconds(10);
    /// One deadline for the whole request body, counted from the end of the
    /// head. The body earns one more second for every 64 KiB of content
    /// received, so the longest a body can take is this plus
    /// MaxBodyBytes / 64 KiB seconds: 286 s by default. A declared length
    /// earns nothing.
    public TimeSpan BodyTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan HandlerTimeout { get; init; } = TimeSpan.FromSeconds(30);
    /// One budget from the first hint or final response write through the last,
    /// including time spent producing streamed content and trailers.
    public TimeSpan WriteTimeout { get; init; } = TimeSpan.FromSeconds(30);
    public TimeSpan AcceptRetryDelay { get; init; } = TimeSpan.FromMilliseconds(100);
    /// <summary>Exact CONNECT destination including port. Null disables CONNECT.</summary>
    public string? TunnelAuthority { get; init; }
    /// <summary>One supported protocol name with optional version. Null disables Upgrade.</summary>
    public string? UpgradeProtocol { get; init; }
    /// <summary>Case-sensitive methods eligible for Upgrade. CONNECT has its own tunnel policy.</summary>
    public ImmutableArray<string> UpgradeMethods { get; init; } = DefaultUpgradeMethods;
    /// <summary>Permit Upgrade after consuming the entire framed request, including trailers.</summary>
    public bool AllowUpgradeWithBody { get; init; }
    /// <summary>Total budget for writing the switching head and running the protocol callback.</summary>
    public TimeSpan HandoffTimeout { get; init; } = TimeSpan.FromSeconds(5);
    /// One deadline across all connections after a graceful stop.
    public TimeSpan ShutdownTimeout { get; init; } = TimeSpan.FromSeconds(30);
    /// Per-connection wait for late peer bytes after sending FIN. A client
    /// still sending after this can lose the reply to a reset.
    public TimeSpan DrainTimeout { get; init; } = TimeSpan.FromMilliseconds(100);
    public int MaxBodyBytes { get; init; } = Limits.BodyBytes;
    /// Limit on reserved decoded request bytes for one listener or one
    /// ServeConnectionAsync call. BodyBudget replaces it.
    public long MaxBufferedBodyBytes { get; init; } = 128L * 1024 * 1024;
    /// <summary>One limit shared by every listener and connection given the
    /// same instance. Null gives each its own MaxBufferedBodyBytes.</summary>
    public RequestBodyBudget? BodyBudget { get; init; }
    /// <summary>Optional shared CPU and memory readings for new work. Null
    /// keeps fixed admission. Hard limits apply in every mode.</summary>
    public AdmissionPressure? AdmissionPressure { get; init; }
    /// <summary>Maximum informational heads per request, including any 100 Continue.</summary>
    public int MaxInterim { get; init; } = Limits.Interim;
    /// <summary>Send 100 Continue when a streaming handler first reads the body, and not before the
    /// handler starts. It can then refuse a request that the client has not sent. Use it with Proxy.</summary>
    public bool ContinueOnRead { get; init; }
    public int MaxRequests { get; init; } = Limits.Requests;

    /// <summary>Source of elapsed time and timers for every deadline. Tests
    /// supply their own to run without waiting. Date fields still use the
    /// system clock.</summary>
    public TimeProvider TimeProvider { get; init; } = TimeProvider.System;

    /// <summary>Counts how exchanges and listener invocations end. Null records nothing.</summary>
    public ServerMetrics? Metrics { get; init; }

    /// <summary>Called when a listener connection ends on an error that is
    /// neither its peer's nor a handler's, such as a failed allocation. The
    /// listener keeps serving. May run on several threads at once.</summary>
    public Action<Exception>? ConnectionError { get; init; }

    // For the runtime and the handlers. An idle process grew by 4 while it served 128 clients.
    const int SpareDescriptors = 64;

    // .NET opens files when it starts a thread. If the thread pool cannot, that is an unhandled
    // OutOfMemoryException on a thread of its own, and the process ends. So do not begin a listener
    // that can take the last descriptor. Other systems have no /proc and are not checked.
    // spec/CONNECTIONS.md, "What if the process may not open enough files?"
    internal void RequireDescriptors()
    {
        if (!OperatingSystem.IsLinux()) return;
        long limit = 0;
        int open;
        try
        {
            const string Name = "Max open files";
            foreach (string line in File.ReadLines("/proc/self/limits"))
                if (line.StartsWith(Name, StringComparison.Ordinal))
                    _ = long.TryParse(line.AsSpan(Name.Length).Trim().ToString().Split(' ')[0], out limit);
            if (limit == 0) return;  // "unlimited", or a form we do not know
            open = Directory.GetFileSystemEntries("/proc/self/fd").Length;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { return; }
        long needed = (long)open + MaxConnections + SpareDescriptors;
        if (limit < needed)
            throw new InvalidOperationException(
                $"This process may open {limit} files, and this listener may need {needed}: {open} are open, {MaxConnections} are for " +
                $"{nameof(MaxConnections)} and {SpareDescriptors} are for the runtime and your handlers. Raise the limit (ulimit -n) or lower {nameof(MaxConnections)}.");
    }

    static void ValidateTimeout(TimeSpan timeout, [System.Runtime.CompilerServices.CallerArgumentExpression(nameof(timeout))] string? name = null)
    {
        if (timeout.TotalMilliseconds is < 1 or > int.MaxValue) throw new ArgumentOutOfRangeException(name);
    }

    internal void Validate(bool bind)
    {
        if (bind)
        {
            ArgumentNullException.ThrowIfNull(Address);
            if (Port is < 1 or > 65535) throw new ArgumentOutOfRangeException(nameof(Port));
            if (Backlog < 1) throw new ArgumentOutOfRangeException(nameof(Backlog));
        }
        ArgumentNullException.ThrowIfNull(TimeProvider);
        if (MaxConnections is < 1 or > 16_384) throw new ArgumentOutOfRangeException(nameof(MaxConnections));
        if (MaxConnectionsPerAddress < 0) throw new ArgumentOutOfRangeException(nameof(MaxConnectionsPerAddress));
        if (MaxBodyBytes is < 0 or > Limits.BodyBytes) throw new ArgumentOutOfRangeException(nameof(MaxBodyBytes));
        if (BodyBudget is { } budget)
        {
            if (budget.Capacity < MaxBodyBytes) throw new ArgumentOutOfRangeException(nameof(BodyBudget));
        }
        else if (MaxBufferedBodyBytes < MaxBodyBytes) throw new ArgumentOutOfRangeException(nameof(MaxBufferedBodyBytes));
        if (MaxInterim is < 1 or > Limits.Interim) throw new ArgumentOutOfRangeException(nameof(MaxInterim));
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
    internal const int Interim = 16;
    internal const int Requests = 1000;
    // From here on a connection makes room even with its next request here (#350).
    internal const int FairRequests = 100;
    internal const int Fields = 100;
    internal const int SectionBytes = 64 * 1024;
    internal const int ReadBufferBytes = 8 * 1024;
    internal const int LineBytes = 8 * 1024;
    internal const int ChunkOverhead = 1024 * 1024;
    // Content in memory, and the content of any request to a server.
    internal const int BodyBytes = 16 * 1024 * 1024;
    // The largest length the parsers read, 1 PiB. Only streams of a client go past BodyBytes (#411).
    internal const long StreamBytes = 1L << 50;
    // Content bytes that earn a request body one more second (#101).
    internal const int BodyRateBytes = 64 * 1024;
}
